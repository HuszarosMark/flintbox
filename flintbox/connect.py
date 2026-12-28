"""Model connections (Goose-style custom providers): local server discovery, URL normalisation, connection test."""
from __future__ import annotations

import asyncio
import re
import time

import httpx

from . import llm, tls

LOCAL = [  # kind, label, base url
    ("ollama", "Ollama", "http://127.0.0.1:11434/v1"),
    ("lmstudio", "LM Studio", "http://127.0.0.1:1234/v1"),
    ("llamacpp", "llama.cpp server", "http://127.0.0.1:8080/v1"),
    ("vllm", "vLLM", "http://127.0.0.1:8000/v1"),
    ("jan", "Jan", "http://127.0.0.1:1337/v1"),
    ("koboldcpp", "KoboldCpp", "http://127.0.0.1:5001/v1"),
    ("tgwui", "text-generation-webui", "http://127.0.0.1:5000/v1"),
    ("localai", "LocalAI", "http://127.0.0.1:8081/v1"),
]


# this computer, private addresses, and names that only exist on a local network ("office-pc", "office-pc.local")
_LAN_RE = re.compile(r"^(localhost|127\.|192\.168\.|10\.|172\.(1[6-9]|2\d|3[01])\.|169\.254\.|\[?::1|"
                     r"[\w-]+(\.local|\.lan|\.home|\.internal)?(:\d+)?(/|$))", re.I)


def normalize_base(url: str) -> str:
    u = url.strip().rstrip("/")
    if not u:
        return u
    if m := re.match(r"https?://", u, re.I):
        u = m[0].lower() + u[m.end():]
    else:
        u = ("http://" if _LAN_RE.match(u) else "https://") + u
    u = re.sub(r"/(chat/completions|completions|models|embeddings)$", "", u)
    return u


def _headers(api_key: str = "", extra: dict | None = None) -> dict:
    h = {"Content-Type": "application/json", **(extra or {})}
    if api_key:
        h["Authorization"] = f"Bearer {api_key}"
    return h


async def _models(c: httpx.AsyncClient, base: str, headers: dict) -> tuple[str, list[str]]:
    """Try base, then base + /v1. Returns (working base, model ids)."""
    tried = [base] + ([base + "/v1"] if not base.endswith("/v1") and "/v1" not in base else [])
    last = None
    for b in tried:
        try:
            r = await c.get(b + "/models", headers=headers)
            if r.status_code == 200:
                try:
                    data = r.json()
                except ValueError:
                    data = None
                items = data.get("data", data.get("models")) if isinstance(data, dict) else data
                if isinstance(items, list):
                    ids = [m.get("id") or m.get("name") for m in items if isinstance(m, dict)]
                    return b, [i for i in ids if i]
                last = f"{b}/models gives no list of models"  # some servers answer every address with 200
                continue
            last = f"HTTP {r.status_code}: {r.text[:200]}"
        except httpx.HTTPError as e:
            last = f"{e.__class__.__name__}: {e}"
    raise RuntimeError(last or "not reachable")


async def detect() -> list[dict]:
    async with httpx.AsyncClient(timeout=1.5, trust_env=False) as c:
        async def probe(kind, label, base):
            try:
                b, models = await _models(c, base, _headers())
                return {"kind": kind, "name": label, "base_url": b, "models": models}
            except Exception:  # noqa: BLE001
                return None
        found = await asyncio.gather(*(probe(*x) for x in LOCAL))
    return [f for f in found if f]


async def context_length(c: httpx.AsyncClient, base: str, model: str, headers: dict) -> int | None:
    root = re.sub(r"/v1$", "", base)
    # llama.cpp server
    try:
        r = await c.get(root + "/props", headers=headers)
        if r.status_code == 200:
            j = r.json()
            n = (j.get("default_generation_settings") or {}).get("n_ctx") or j.get("n_ctx")
            if n:
                return int(n)
    except Exception:  # noqa: BLE001
        pass
    # Ollama
    if model:
        try:
            r = await c.post(root + "/api/show", json={"model": model}, headers=headers)
            if r.status_code == 200:
                j = r.json()
                m = re.search(r"num_ctx\s+(\d+)", j.get("parameters") or "")
                if m:
                    return int(m.group(1))
                for k, v in (j.get("model_info") or {}).items():
                    if k.endswith(".context_length"):
                        return min(int(v), 32768)  # Ollama's default num_ctx is lower than the model max
        except Exception:  # noqa: BLE001
            pass
    # LM Studio
    try:
        r = await c.get(root + "/api/v0/models", headers=headers)
        if r.status_code == 200:
            for m in r.json().get("data", []):
                if m.get("id") == model:
                    return int(m.get("loaded_context_length") or m.get("max_context_length") or 0) or None
    except Exception:  # noqa: BLE001
        pass
    # OpenRouter-style metadata in /models
    try:
        r = await c.get(base + "/models", headers=headers)
        for m in (r.json().get("data") or []):
            if m.get("id") == model and m.get("context_length"):
                return int(m["context_length"])
    except Exception:  # noqa: BLE001
        pass
    return None


async def test(base_url: str, api_key: str = "", model: str = "", headers: dict | None = None,
               chat: bool = True, cert: str = "") -> dict:
    base = normalize_base(base_url)
    h = _headers(api_key, headers)
    out: dict = {"ok": False, "base_url": base}
    from . import policy
    if not policy.provider_allowed(base):
        return {**out, "error": f"Your organization's policy does not allow the model endpoint {base}.", "models": []}
    async with httpx.AsyncClient(timeout=httpx.Timeout(10, read=90), verify=tls.verify({"cert": cert}, base), trust_env=tls.by_proxy(base)) as c:
        try:
            base, models = await _models(c, base, h)
            out.update(base_url=base, models=models)
        except Exception as e:  # noqa: BLE001
            out["models"], out["models_error"] = [], str(e)
            if tls.untrusted(e):  # the user may compare its fingerprint and trust it for this connection
                out["models_error"] = "The server's certificate is not trusted by this computer."
                out["certificate"] = await asyncio.to_thread(tls.presented, base)
                return out
        model = model or (out.get("models") or [""])[0]
        out["model"] = model
        if model:
            out["context_length"] = await context_length(c, base, model, h)
        if chat and model:
            t0 = time.time()
            try:
                for _ in range(3):  # some services want other parameters for their newer models
                    r = await c.post(base + "/chat/completions", headers=h, json=llm.adapt({
                        "model": model, "max_tokens": 24, "temperature": 0, "stream": False,
                        "messages": [{"role": "user", "content": "Reply with exactly: OK"}]}, base))
                    if r.status_code < 400 or not llm.learn(base, model, f"HTTP {r.status_code}: {r.text[:800]}"):
                        break
                out["latency_ms"] = int((time.time() - t0) * 1000)
                if r.status_code >= 400:
                    out["error"] = f"HTTP {r.status_code}: {r.text[:300]}"
                else:
                    msg = r.json()["choices"][0]["message"]
                    out["reply"] = (msg.get("content") or msg.get("reasoning_content") or "").strip()[:200]
                    out["ok"] = True
            except Exception as e:  # noqa: BLE001
                out["error"] = f"{e.__class__.__name__}: {e}"
        elif out.get("models"):
            out["ok"] = True
        elif not out.get("error"):
            out["error"] = out.get("models_error", "No model available")
    return out
