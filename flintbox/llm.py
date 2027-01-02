"""OpenAI-compatible streaming client tuned for local models (llama.cpp, Ollama, LM Studio, vLLM).

Handles: native tool_calls, reasoning_content / <think> tags, and Hermes-style <tool_call> JSON in text
(Qwen/Hermes fallback when the server does not parse tool calls itself).
"""
from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from typing import Awaitable, Callable

import httpx

from . import tls
from .repeats import loop

Delta = Callable[[str, str], Awaitable[None]]  # (kind: "text"|"thinking", chunk)

_TOOL_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)
_FN_RE = re.compile(r"<function=([\w\-\.]+)>(.*?)</function>", re.S)
_PARAM_RE = re.compile(r"<parameter=([\w\-]+)>[ \t]*(?:\r?\n)?(.*?)(?:\r?\n[ \t]*)?</parameter>", re.S)


class LLMError(Exception):
    pass


_other: dict[tuple[str, str], set[str]] = {}  # (address, model) -> what this service refused: "max_tokens", "temperature"


def learn(base: str, model: str, error: str) -> bool:
    """Does the answer refuse a parameter that can be sent another way? It is remembered; True: ask again."""
    if not error.startswith(("HTTP 400", "HTTP 422")):
        return False
    known, new = _other.setdefault((base, model), set()), set()
    if "max_completion_tokens" in error:
        new.add("max_tokens")
    if re.search(r"temperature", error) and re.search(r"unsupported|not support|only the default|deprecated", error, re.I):
        new.add("temperature")
    if "chat_template_kwargs" in error:  # the switch for thinking of local servers; services like OpenAI's do not know it
        new.add("chat_template_kwargs")
    new -= known
    known |= new
    return bool(new)


def _reported(error) -> str:
    """An error a model server sends in the middle of an answer, in words: often an object with a type, a code and a message."""
    said = str((error.get("message") if isinstance(error, dict) else "") or error).strip()
    if m := re.match(r"the engine stopped unexpectedly\b[^:]*:?\s*", said, re.I):  # PolyStrata; its server starts the engine anew
        rest = said[m.end():][:300]
        return "The model's program ended while it was working on the answer. Send your message again: it starts anew." + (f" Its last words: {rest}" if rest else "")
    return f"The model server reports an error: {said[:800]}"


def adapt(body: dict, base: str) -> dict:
    """The request as this service wants it for this model."""
    no = _other.get((base, body.get("model")), ())
    if "max_tokens" in no and "max_tokens" in body:
        body["max_completion_tokens"] = body.pop("max_tokens")
    if "temperature" in no:
        body.pop("temperature", None)
    if "chat_template_kwargs" in no:
        body.pop("chat_template_kwargs", None)
    return body


_NO_VRAM = re.compile(r"not enough VRAM", re.I)  # PolyStrata: no room for the conversation beside other programs


async def or_stop(work, stop_event, grace: float = 0) -> tuple[bool, object]:
    """(True, its result) of `work`, or (False, None) when the user pressed Stop first: it is cancelled then, after `grace`
    seconds in which it may still end by itself."""
    if stop_event is None:
        return True, await work
    job, stop = asyncio.ensure_future(work), asyncio.ensure_future(stop_event.wait())
    try:
        await asyncio.wait({job, stop}, return_when=asyncio.FIRST_COMPLETED)
        if not job.done() and grace:
            await asyncio.wait({job}, timeout=grace)
        return (True, job.result()) if job.done() else (False, None)
    finally:
        stop.cancel()
        if not job.done():
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)


async def _lines(r: httpx.Response):
    """The lines of a stream, divided at line feeds only: httpx also divides at U+2028 and others, which may stand in the JSON."""
    rest = b""
    async for part in r.aiter_bytes():
        *whole, rest = (rest + part).split(b"\n")
        for line in whole:
            yield line.decode("utf-8", "replace").rstrip("\r")
    if rest:
        yield rest.decode("utf-8", "replace")


class ThinkSplitter:
    """Streams text while routing <think>...</think> blocks to the thinking channel."""

    def __init__(self):
        self.buf = ""
        self.in_think = False
        self.apart = False  # the server sends the thoughts separately: a tag in the answer is part of the answer
        self.line = ""  # what the answer has on its current line

    def feed(self, s: str) -> list[tuple[str, str]]:
        self.buf += s
        out = []
        while self.buf:
            tag = "</think>" if self.in_think else "<think>"
            i = self.buf.find(tag)
            if i >= 0 and not self.in_think:
                self.line = (self.line + self.buf[:i]).rpartition("\n")[2]
                if self.apart or self.line.strip():  # in the middle of a sentence: the answer talks about the tag
                    out.append(("text", self.buf[:i + len(tag)]))
                    self.buf, self.line = self.buf[i + len(tag):], self.line + tag
                    continue
            if i >= 0:
                if i:
                    out.append(("thinking" if self.in_think else "text", self.buf[:i]))
                self.buf = self.buf[i + len(tag):]
                self.in_think = not self.in_think
                continue
            # keep a possible partial tag at the end
            keep = 0
            for k in range(1, len(tag)):
                if self.buf.endswith(tag[:k]):
                    keep = k
            emit = self.buf[: len(self.buf) - keep]
            if emit:
                out.append(("thinking" if self.in_think else "text", emit))
                if not self.in_think:
                    self.line = (self.line + emit).rpartition("\n")[2]
            self.buf = self.buf[len(self.buf) - keep:]
            break
        return out

    def flush(self) -> list[tuple[str, str]]:
        b, self.buf = self.buf, ""
        return [("thinking" if self.in_think else "text", b)] if b else []


def unread_tool_call(text: str) -> bool:
    """Does the text hold a call that could not be read, for example because it was cut off? Not one in a code example."""
    plain = re.sub(r"(?s)```.*?(?:```|\Z)|`[^`\n]*`", "", text)
    return bool(re.search(r"(?m)^\s*(?:<tool_call>\s*(?:\{|<function=|\Z)|<function=[\w\-.]+>)", plain))


def _example(text: str, m: re.Match) -> bool:
    """Does this call stand in a code block or `code` of an answer that explains something? A model that puts its whole answer
    into a code block means the call."""
    without = lambda s: re.sub(r"</?tool_call>", "", _FN_RE.sub("", _TOOL_RE.sub("", s)))  # the text of a call may hold code blocks of its own  # noqa: E731
    fence = r"(?m)^[ \t]*(?:```|~~~)"
    if not re.sub(fence + r"[^\n]*$", "", without(text)).strip("` \t\r\n"):
        return False
    before = re.sub(r"<tool_call>\s*$", "", text[:m.start()])
    after = re.sub(r"^\s*</tool_call>", "", text[m.end():])
    if len(re.findall(fence, without(before))) % 2:
        return True
    return before.rstrip().endswith("`") and after.lstrip().startswith("`")


def parse_text_tool_calls(text: str) -> tuple[str, list[dict]]:
    """Extract Hermes/Qwen style tool calls embedded in plain text. Calls that are only shown as an example stay in the text."""
    calls = []
    keep = {m.start() for rx in (_TOOL_RE, _FN_RE) for m in rx.finditer(text) if _example(text, m)}
    for m in _TOOL_RE.finditer(text):
        if m.start() in keep:
            continue
        raw = m.group(1)
        try:
            d = json.loads(raw, strict=False)  # small models write real line breaks into the strings
            calls.append(_mk_call(d.get("name"), d.get("arguments", d.get("parameters", {}))))
        except Exception:
            fm = _FN_RE.search(raw)
            if fm:
                calls.append(_mk_call(fm.group(1), {k: v for k, v in _PARAM_RE.findall(fm.group(2))}))
    if not calls:  # Qwen3-coder XML format without JSON
        for fm in _FN_RE.finditer(text):
            if fm.start() not in keep:
                calls.append(_mk_call(fm.group(1), dict(_PARAM_RE.findall(fm.group(2)))))
        if calls:
            text = _FN_RE.sub(lambda m: m[0] if m.start() in keep else "", text)
            if not keep:
                text = text.replace("<tool_call>", "").replace("</tool_call>", "")
    else:
        text = _TOOL_RE.sub(lambda m: m[0] if m.start() in keep else "", text)
    return text.strip(), calls


def _is_object(args) -> bool:
    try:
        return isinstance(json.loads(args) if isinstance(args, str) else args, dict)
    except ValueError:
        return False


def _mk_call(name, args) -> dict:
    if not isinstance(args, str):
        args = json.dumps(args, ensure_ascii=False)
    return {"id": "call_" + uuid.uuid4().hex[:12], "type": "function", "function": {"name": name or "", "arguments": args}}


def speed(usage: dict, timings: dict, seconds: float) -> dict:
    """How fast the answer was written: {"tokens", "seconds"} – the server's own figures when it sends them, else the
    token count over the time the answer took to arrive. Reading the prompt is not part of it. {} when unknown."""
    try:
        n, ms = int(timings.get("predicted_n") or 0), float(timings.get("predicted_ms") or 0)
        if n > 1 and ms > 0:
            return {"tokens": n, "seconds": round(ms / 1000, 3)}
        n = int(usage.get("completion_tokens") or 0)
    except (TypeError, ValueError):
        return {}
    if n > 1 and seconds >= 0.2:  # a shorter time means the answer came in one piece: nothing to measure
        return {"tokens": n, "seconds": round(seconds, 3)}
    return {}


_VISION: dict[tuple, tuple[float, bool]] = {}  # (address, model, engine) -> (when, can it read images)


_CTX: dict[tuple, tuple[float, int]] = {}  # (address, context in the settings, start) -> (when asked, the context the running server has)


class LLM:
    def __init__(self, provider: dict, model: str, timeout: float = 600):
        self.provider = provider
        self.model = model or (provider.get("models") or [""])[0]
        self.base = provider["base_url"].rstrip("/")
        self.headers = {"Content-Type": "application/json", **(provider.get("headers") or {})}
        if provider.get("api_key"):
            self.headers["Authorization"] = f"Bearer {provider['api_key']}"
        self.timeout = timeout
        self._proc = None
        self.private = False  # an incognito conversation: refuse a server that would write it to the disk
        self.context_length = int(provider.get("context_length") or 32768)
        if provider.get("engine"):  # the memory plan may have given the model less than its settings ask for
            from . import engine
            planned = (engine.PLANS.get(provider["engine"]) or {}).get("ctx")
            self.context_length = min(self.context_length, int(planned or self.context_length))

    async def _engine(self):
        from . import policy
        if not policy.provider_allowed(self.base, bool(self.provider.get("engine"))):
            raise LLMError(f"Your organization's policy does not allow the model endpoint {self.base}.")
        if self.provider.get("engine"):  # a llama.cpp model managed by Flintbox: start it on first use
            from . import engine
            await engine.ensure(self.provider["engine"])
            now = engine.connection(self.provider)
            if now["base_url"] != self.base:  # somebody else had its port
                self.provider, self.base = now, now["base_url"].rstrip("/")
                self.headers["Authorization"] = f"Bearer {now['api_key']}"

    async def real_context(self) -> int:
        """context_length, but not more than a model that another Flintbox program started really has: its plan is not known here."""
        eid = self.provider.get("engine")
        if not eid:
            return self.context_length
        from . import engine
        if (engine.PLANS.get(eid) or {}).get("ctx"):
            return self.context_length
        now = engine.connection(self.provider)
        key = now["base_url"], self.provider.get("context_length"), engine.starts(eid)
        t, n = _CTX.get(key, (0.0, 0))
        if time.monotonic() - t > 60:
            n = 0
            try:
                async with httpx.AsyncClient(timeout=httpx.Timeout(2, connect=0.3), trust_env=False) as c:
                    r = await c.get(now["base_url"].removesuffix("/v1") + "/props", headers={"Authorization": f"Bearer {now.get('api_key') or ''}"})
                    n = int((r.json().get("default_generation_settings") or {}).get("n_ctx") or 0) if r.status_code == 200 else 0
            except (httpx.HTTPError, ValueError, AttributeError, TypeError):
                pass  # it does not run yet
            if n:
                _CTX[key] = (time.monotonic(), n)
        self.context_length = min(self.context_length, n or self.context_length)
        return self.context_length

    async def list_models(self) -> list[str]:
        await self._engine()
        async with httpx.AsyncClient(timeout=10, verify=tls.verify(self.provider), trust_env=tls.by_proxy(self.base)) as c:
            r = await c.get(f"{self.base}/models", headers=self.headers)
            r.raise_for_status()
            return [m["id"] for m in r.json().get("data", [])]

    def _vision_key(self) -> tuple:
        return self.base, self.model, str(self.provider.get("engine") or "")

    def set_vision(self, can: bool):
        _VISION[self._vision_key()] = (time.monotonic(), can)

    async def vision(self) -> bool | None:
        """Can the model read images? llama-server and Ollama say so; None: unknown, only trying tells."""
        known = _VISION.get(self._vision_key())
        if known and time.monotonic() - known[0] < 600:
            return known[1]
        await self._engine()
        root, can = self.base.removesuffix("/v1"), None
        try:
            async with httpx.AsyncClient(timeout=5, verify=tls.verify(self.provider), trust_env=tls.by_proxy(self.base)) as c:
                r = await c.get(f"{root}/props", headers=self.headers)
                if r.status_code == 200:
                    can = (r.json().get("modalities") or {}).get("vision")
                if can is None:
                    r = await c.post(f"{root}/api/show", headers=self.headers, json={"model": self.model})
                    if r.status_code == 200 and isinstance(r.json().get("capabilities"), list):
                        can = "vision" in r.json()["capabilities"]
        except (httpx.HTTPError, ValueError, AttributeError):
            pass
        if can is not None:
            self.set_vision(bool(can))
        return can

    async def complete(self, messages, tools=None, temperature=0.6, max_tokens=4096,
                       on_delta: Delta | None = None, stop_event=None, extra: dict | None = None) -> dict:
        eid, shown = self.provider.get("engine"), False

        async def delta(kind, s):
            nonlocal shown
            shown = True
            await on_delta(kind, s)

        async def ask():
            return await self._complete(messages, tools, temperature, max_tokens, delta if on_delta else None, stop_event, extra)

        try:
            return await ask()
        except LLMError as e:
            if not (eid and _NO_VRAM.search(str(e))):
                raise
            from . import engine
            again = await engine.make_room(eid, self._proc)
            if again and not shown and not (stop_event is not None and stop_event.is_set()):
                try:
                    return await ask()
                except LLMError as e2:
                    if not _NO_VRAM.search(str(e2)):
                        raise
                    again = False
            raise LLMError(await self._no_vram(again)) from e

    async def _no_vram(self, restarted: bool) -> str:
        if restarted:  # part of the answer was already shown, so it is not simply written again
            return ("The graphics memory ran out in the middle of the answer. The model was started again with more room for "
                    "the conversation: send \"continue\".")
        from . import memplan
        cards = await asyncio.to_thread(memplan.gpus, 0)
        names = await asyncio.to_thread(memplan.holders, cards[0]["total_mib"]) if cards else []
        return ("Not enough graphics memory for this conversation"
                + (f" ({cards[0]['free_mib']} MiB of {cards[0]['total_mib']} MiB free)" if cards else "") + ". "
                + (f"Besides the model, these programs use the most: {', '.join(names)}. Save your work and close or restart "
                   "them, " if names else "Close other programs that use the graphics card, ")
                + "then send the message again. A new conversation or a smaller model also needs less.")

    async def _broken(self, e: httpx.HTTPError) -> str:
        """Why the answer broke off. The text of such an error is often empty."""
        if self._proc and isinstance(e, httpx.TransportError):
            from . import engine
            m = engine.get(self.provider.get("engine") or "")
            end = time.monotonic() + 8  # the connection is gone first; giving gigabytes of graphics memory back takes seconds
            while time.monotonic() < end:
                if self._proc.poll() is not None:
                    return "The model's program ended while it was working on the answer. Send your message again: Flintbox starts it anew."
                if not m or await engine._healthy(m["port"]):  # it goes on: something else broke the connection
                    break
                await asyncio.sleep(0.1)
        why = str(e).strip() or ("no answer in time" if isinstance(e, httpx.TimeoutException) else "the model server closed the connection")
        return f"Connection to model failed ({self.base}): {why}"

    async def _complete(self, messages, tools, temperature, max_tokens, on_delta, stop_event, extra) -> dict:
        for _ in range(3):  # a service may refuse one parameter after the other
            try:
                return await self._request(messages, tools, temperature, max_tokens, on_delta, stop_event, extra)
            except LLMError as e:
                if self.provider.get("engine") or not learn(self.base, self.model, str(e)):
                    raise
        return await self._request(messages, tools, temperature, max_tokens, on_delta, stop_event, extra)

    async def _request(self, messages, tools, temperature, max_tokens, on_delta, stop_event, extra) -> dict:
        if self.private:
            from . import incognito
            pictures = any(isinstance(p, dict) and p.get("type") == "image_url"
                           for m in messages if isinstance(m.get("content"), list) for p in m["content"])
            if why := incognito.blocked(self.provider, pictures):
                raise LLMError(why)
        nothing = {"content": "", "reasoning": "", "tool_calls": [], "usage": {}, "finish_reason": "stopped", "speed": {}}
        if not (await or_stop(self._engine(), stop_event))[0]:  # it goes on loading and is there for the next message
            return nothing
        if self.provider.get("engine"):
            from . import engine
            self._proc = engine.PROCS.get(self.provider["engine"])  # the process that gets this request
        body = {"model": self.model, "messages": messages, "stream": True,
                "temperature": temperature, "max_tokens": max_tokens,
                "stream_options": {"include_usage": True}, **(extra or {})}
        adapt(body, self.base)
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        content, reasoning = [], []
        calls: dict[int, dict] = {}
        usage, finish, timings = {}, None, {}
        t_first = t_last = 0.0  # when the first and the last piece of the answer arrived
        splitter = ThinkSplitter()

        async def emit(kind, s):
            (reasoning if kind == "thinking" else content).append(s)
            if on_delta and s:
                await on_delta(kind, s)

        async def read():
            nonlocal usage, finish, timings, t_first, t_last
            async with httpx.AsyncClient(timeout=httpx.Timeout(self.timeout, connect=15), verify=tls.verify(self.provider), trust_env=tls.by_proxy(self.base)) as c:
                async with c.stream("POST", f"{self.base}/chat/completions", headers=self.headers, json=body) as r:
                    if r.status_code >= 400:
                        txt = (await r.aread()).decode("utf-8", "replace")
                        raise LLMError(f"HTTP {r.status_code}: {txt[:800]}")
                    async for line in _lines(r):
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            ev = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        if ev.get("error"):
                            raise LLMError(_reported(ev["error"]))
                        if ev.get("usage"):
                            usage = ev["usage"]
                        if isinstance(ev.get("timings"), dict):  # llama-server measures itself
                            timings = ev["timings"]
                        for ch in ev.get("choices") or []:
                            d = ch.get("delta") or {}
                            finish = ch.get("finish_reason") or finish
                            if any(d.get(k) for k in ("content", "reasoning_content", "reasoning", "tool_calls")):
                                t_last = time.perf_counter()
                                t_first = t_first or t_last
                            rc = d.get("reasoning_content") or d.get("reasoning")
                            if rc:
                                splitter.apart = not splitter.in_think
                                await emit("thinking", rc)
                            if d.get("content"):
                                for kind, s in splitter.feed(d["content"]):
                                    await emit(kind, s)
                            for tc in d.get("tool_calls") or []:
                                i = tc.get("index", len(calls))
                                slot = calls.setdefault(i, {"id": "", "type": "function",
                                                            "function": {"name": "", "arguments": ""}})
                                if tc.get("id"):
                                    slot["id"] = tc["id"]
                                fn = tc.get("function") or {}
                                if fn.get("name"):
                                    slot["function"]["name"] += fn["name"]
                                if fn.get("arguments"):
                                    a = fn["arguments"]
                                    slot["function"]["arguments"] += a if isinstance(a, str) else json.dumps(a)

        try:
            if not (await or_stop(read(), stop_event))[0]:  # closing the connection makes the server stop too
                finish = "stopped"
        except httpx.HTTPError as e:
            raise LLMError(await self._broken(e)) from e
        for kind, s in splitter.flush():
            await emit(kind, s)

        text = "".join(content)
        tool_calls = [calls[i] for i in sorted(calls)]
        for tc in tool_calls:
            tc["id"] = tc["id"] or "call_" + uuid.uuid4().hex[:12]
        # the template had opened the thought already, so its beginning was not marked (a tag inside a line is part of the answer)
        # inside a line it only counts when it is the only tag and stands directly behind the thought, not quoted
        if not reasoning and (end := re.search(r"^[ \t]*</think>|</think>[ \t]*$", text, re.M) or text.count("</think>") == 1 and "<think>" not in text
                              and re.search(r"(?<=[.!?…。）)])</think>(?![\"'`])|(?<=[^\s\"'`(\[])</think>(?=[^\s\"'`)\],.;:])", text)):
            before, _, after = text[end.start():].partition("</think>")
            reasoning.append(text[:end.start()] + before)
            text = after
        if finish == "stopped":
            tool_calls = [tc for tc in tool_calls if _is_object(tc["function"]["arguments"])]  # the last one may be half
        if not tool_calls and ("<tool_call>" in text or "<function=" in text):
            text, tool_calls = parse_text_tool_calls(text)
        # PolyStrata ends an answer that repeats one token and calls it "length"; other servers let it go on to the token limit
        stuck = finish == "length" and bool(loop("".join(content)) or not text.strip() and loop("".join(reasoning)))
        return {"stuck": stuck, "unread_call": not tool_calls and finish != "stopped" and unread_tool_call(text), "content": text.strip(), "reasoning": "".join(reasoning).strip(),
                "tool_calls": tool_calls, "usage": usage, "finish_reason": finish,
                "speed": speed(usage, timings, t_last - t_first)}

    async def simple(self, system: str, user: str, max_tokens=2048, think: bool = True, stop_event=None, everywhere: bool = False) -> str:
        """One question, one answer. A thinking model can use up `max_tokens` before it answers: `think=False` asks
        Flintbox's own engine to answer directly, and an empty answer is asked for again that way. everywhere: other
        servers are asked for it too, such as Flintbox Serve on another computer."""
        own = bool(self.provider.get("engine"))
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        direct = {"chat_template_kwargs": {"enable_thinking": False}}
        r = await self.complete(msgs, temperature=0.3, max_tokens=max_tokens, stop_event=stop_event, extra=direct if (own or everywhere) and not think else None)
        if own and think and r["reasoning"] and not r["content"]:
            r = await self.complete(msgs, temperature=0.3, max_tokens=max_tokens, stop_event=stop_event, extra=direct)
        return r["content"]
