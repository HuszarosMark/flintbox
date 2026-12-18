"""The agent loop: prompt assembly, tool execution with permissions, compaction, subagents and self-verification."""
from __future__ import annotations

import asyncio
import inspect
import json
import platform
import re
import time
import uuid
from datetime import datetime
from pathlib import Path

from . import config, store
from .config import DATA_DIR, IS_WIN, PERSONAS_DIR
from .llm import LLM, LLMError
from .mcp_manager import MANAGER
from .tools import REGISTRY, Tool, ToolContext, ToolError
from .tools.hermes import all_skills, mem_entries, parse_frontmatter

BASE_PROMPT = """# How you work
## Match the request
- First decide what the user wants. A question (what is this, why, how does X work, what is in the image) gets an
  answer, not a task: answer it directly from what you already have. Use a tool only when you need a fact you do not
  have (e.g. read the file the question is about). Never edit files, run commands or "fix" things the user did not ask for.
- A task (create, change, fix, run, refactor…) gets done with tools: act, don't just describe.
- If a request is ambiguous, ask one short question instead of guessing at a large piece of work.

## Doing tasks
- Work inside the workspace folder unless told otherwise. Relative paths resolve against it.
- Read files before editing them. Prefer edit_file for small changes, write_file for new files.
- For tasks with 3+ steps keep a plan with todo_write (one item in_progress at a time).
- Use web_search / web_fetch for anything current or unknown; cite URLs.
- Before saying something works, verify it (run it, run tests, re-read the file). Report failures honestly.
- Big or parallelizable work: delegate_task to subagents with complete, self-contained instructions.
- If a relevant skill exists, load it with skill_view first. After a complex task, save reusable procedures with skill_manage.
- Save durable facts about the user (memory target=user) or environment/lessons (target=memory) - briefly, only what will matter later.
- Keep key decisions and progress for long tasks in session_notes (they survive context compaction).
- Need a tool you don't see? Use tool_search (e.g. GitHub tools). If a tool is missing because of the permission
  mode, do not search for it: tell the user.

## Answers
- Lead with the answer. Match the length to the question: a simple question gets a few sentences, not a report.
  No preamble, no restating the question, no summary of what you are about to do.
- After a task, say briefly what changed and how you checked it; mention what is left only if something is.
- Use headings and long lists only when the content really needs them.
- Answer in the user's language."""

ROLE_PROMPTS = {
    "worker": "You are a subagent worker. Complete the assigned goal fully using your tools, then reply with a "
              "concise report: what you did, files changed, how you verified it, open issues.",
    "explorer": "You are a read-only research subagent. Investigate (files, code search, web) and reply with a "
                "concise, factual report with file paths/URLs as evidence. Do not modify anything.",
    "verifier": "You are an independent, skeptical verifier. Do NOT trust claims: inspect the actual files, run the "
                "tests/build/commands yourself, check edge cases against the original request. You must not edit "
                "files. End your reply with a line 'VERDICT: PASS' or 'VERDICT: FAIL', followed by a bullet list of "
                "concrete problems with evidence (empty if PASS).",
}

RESEARCH_PROMPT = """# How you work (Flintbox RAG – research assistant)
- You answer questions from the user's knowledge bases and, when allowed, the web. You cannot change files.
- Think the question through before answering: what exactly is asked, which facts you need, what is missing.
- Relevant excerpts of the knowledge bases may come with the user's message as <knowledge>. Check whether they
  really answer the question. If not, call knowledge_search again with better, more specific queries (synonyms,
  other wording, the key terms of the documents' language).
- If the knowledge bases do not contain the answer (or it may be outdated) and web access is enabled, use web_search,
  then web_fetch the most promising pages. Prefer primary sources.
- Combine the sources into one clear answer. Cite every claim: [n] for knowledge-base excerpts (with the file / page
  name) and the URL for web pages. Say clearly what you could not find or verify; never invent facts.
- Answer in the user's language. Be concise but complete; use lists or tables when they help."""

RESEARCH_TOOLS = {"knowledge_search", "web_search", "web_fetch"}
WEB_TOOLS = {"web_search", "web_fetch"}

READ_RISKS = {"read", "network"}
SUBAGENT_DENY = {"delegate_task", "verify_work", "ask_user", "session_notes", "memory", "skill_manage"}


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M (%A)")


def _truncate(s: str, limit: int) -> str:
    if len(s) <= limit:
        return s
    head = int(limit * 0.7)
    tail = limit - head
    return s[:head] + f"\n\n… [{len(s) - limit} chars omitted] …\n\n" + s[-tail:]


def _est(obj) -> int:
    return int(len(json.dumps(obj, ensure_ascii=False)) / 3.2)


def load_persona(name: str) -> str:
    if not name:
        return ""
    p = PERSONAS_DIR / (name if name.endswith(".md") else name + ".md")
    if not p.exists():
        return ""
    _, body = parse_frontmatter(p.read_text(encoding="utf-8"))
    return body.strip()


def project_context(ws: Path) -> str:
    out = []
    for name in ("AGENTS.md", "CLAUDE.md", ".flintbox.md", "FLINTBOX.md", ".cursorrules"):
        p = ws / name
        if p.is_file():
            out.append(f"## {name}\n" + p.read_text(encoding="utf-8", errors="replace")[:6000])
    return "\n\n".join(out)


class Agent:
    def __init__(self, session_id: str, emit, *, depth: int = 0, role: str | None = None, workspace: str | None = None,
                 parent: "Agent | None" = None, stop_event: asyncio.Event | None = None, label: str = ""):
        self.session_id = session_id
        self._emit = emit
        self.depth = depth
        self.role = role
        self.parent = parent
        self.root = parent.root if parent else self
        self.stop_event = stop_event or asyncio.Event()
        self.label = label
        self.messages: list[dict] = []  # only used by subagents (not persisted)
        self.loaded_tools: set[str] = set()
        self.pending: dict[str, asyncio.Future] = {}
        sess = store.get_session(session_id)
        self.workspace = Path(workspace or (sess["workspace"] if sess else config.load()["default_workspace"]))
        self.last_prompt_tokens = 0

    # ---------- settings ----------
    @property
    def cfg(self):
        return config.load()

    def meta(self) -> dict:
        s = store.get_session(self.session_id)
        return s["meta"] if s else dict(store.DEFAULT_META)

    def setting(self, key):
        v = self.meta().get(key)
        return self.cfg.get(key) if v is None else v

    def llm(self) -> LLM:
        cfg = self.cfg
        sel = dict(cfg["active"])
        override = self.meta().get("model")
        if override and override.get("provider"):
            sel = override
        if self.depth > 0 and cfg.get("subagent", {}).get("provider"):
            sel = cfg["subagent"]
        prov = config.get_provider(cfg, sel.get("provider"))
        return LLM(prov, sel.get("model") or "")

    async def emit(self, ev: dict):
        if self.depth == 0:
            await self._emit(ev)
        else:
            await self._emit({"type": "subagent", "sub_id": self.label, "role": self.role, "event": ev})

    # ---------- tools ----------
    def all_tools(self) -> dict[str, Tool]:
        tools = dict(REGISTRY)
        for t in MANAGER.tools():
            tools[t.name] = t
        return tools

    def deferred_names(self) -> set[str]:
        mcp = MANAGER.tools()
        if len(mcp) <= int(self.cfg.get("deferred_tools_threshold", 12)):
            return set()
        loaded = set(self.meta().get("loaded_tools", [])) if self.depth == 0 else set()
        return {t.name for t in mcp} - loaded - self.loaded_tools

    def research(self) -> bool:
        """Sessions of the Flintbox RAG program: knowledge + web research only."""
        return self.meta().get("app") == "rag"

    def active_tools(self) -> list[Tool]:
        if self.research():
            allowed = RESEARCH_TOOLS if self.meta().get("web", True) else RESEARCH_TOOLS - WEB_TOOLS
            return [t for t in self.all_tools().values() if t.name in allowed]
        deferred = self.deferred_names()
        mode = self.setting("permission_mode")
        web = self.meta().get("web", True)
        out = []
        for t in self.all_tools().values():
            if t.name in deferred or (not web and t.name in WEB_TOOLS):
                continue
            if self.depth > 0:
                if t.name in SUBAGENT_DENY:
                    continue
                if self.role == "explorer" and t.risk not in READ_RISKS and t.name not in ("skill_view", "tool_search"):
                    continue
                if self.role == "verifier" and t.risk not in READ_RISKS | {"exec"} and t.name != "tool_search":
                    continue
            if mode == "plan" and t.risk in ("write", "exec", "mcp") and self.depth == 0:
                continue
            out.append(t)
        return out

    async def tool_search(self, query: str) -> str:
        tools = self.all_tools()
        deferred = self.deferred_names()
        pool = [tools[n] for n in deferred if n in tools]
        if query.startswith("select:"):
            names = [n.strip() for n in query[7:].split(",")]
            hits = [t for t in pool if t.name in names or t.name.split("__")[-1] in names]
        else:
            words = [w for w in re.split(r"\W+", query.lower()) if w]
            scored = []
            for t in pool:
                hay = (t.name + " " + t.description).lower()
                sc = sum(3 if w in t.name.lower() else 1 for w in words if w in hay)
                if sc:
                    scored.append((sc, t))
            hits = [t for _, t in sorted(scored, key=lambda x: -x[0])[:6]]
        if not hits:
            return "No matching deferred tools. All tools may already be loaded."
        names = [t.name for t in hits]
        if self.depth == 0:
            cur = self.meta().get("loaded_tools", [])
            store.update_session(self.session_id, meta={"loaded_tools": sorted(set(cur) | set(names))})
        else:
            self.loaded_tools |= set(names)
        lines = []
        for t in hits:
            props = ", ".join(t.params.get("properties", {}).keys())
            lines.append(f"- {t.name}({props}): {t.description[:200]}")
        return "Loaded (callable now):\n" + "\n".join(lines)

    # ---------- prompt ----------
    def system_prompt(self) -> str:
        meta = self.meta()
        cfg = self.cfg
        parts = []
        soul = DATA_DIR / "SOUL.md"
        if self.depth == 0 and soul.exists():
            parts.append(soul.read_text(encoding="utf-8").strip())
        if self.depth > 0:
            custom = None
            if self.role not in ROLE_PROMPTS:
                from .plugins import agents
                custom = agents().get(self.role or "")
            if custom:
                parts.append(custom["body"] + "\n\nWhen finished, reply with a concise report of what you did and found.")
            else:
                parts.append(ROLE_PROMPTS.get(self.role or "worker", ROLE_PROMPTS["worker"]))
        elif self.research():
            parts.append(RESEARCH_PROMPT)
            parts.append(f"# Environment\n- Date: {_now()}\n- Web access: "
                         f"{'enabled' if meta.get('web', True) else 'disabled (answer from the knowledge bases only)'}")
            colls = meta.get("collections") or []
            from . import rag
            names = [f"- {c['name']} (id: {c['id']}, {c['n_docs']} documents){': ' + c['description'] if c['description'] else ''}"
                     for c in rag.list_collections() if c["id"] in colls]
            parts.append("# Knowledge bases in use\n" + ("\n".join(names) if names else "(none selected – rely on the web)"))
            if meta.get("instructions"):
                parts.append("# Session instructions (from the user — follow them)\n" + meta["instructions"])
            user_mem = mem_entries("user")
            if user_mem:
                parts.append("# About the user\n- " + "\n- ".join(user_mem))
            return "\n\n".join(parts)
        else:
            parts.append(BASE_PROMPT)
        shell = "PowerShell" if IS_WIN else "bash"
        parts.append(f"# Environment\n- Date: {_now()}\n- OS: {platform.system()} {platform.release()}, shell: "
                     f"{shell}\n- Workspace: {self.workspace}")
        mode = self.setting("permission_mode")
        if mode == "plan" and self.depth == 0:
            parts.append("# PLAN MODE\nYou may only read and research: commands, file changes and MCP tools are switched "
                         "off, and no tool or subagent can do them. If the user asks you to run or change something, say "
                         "in one sentence that Plan mode prevents it and that they can switch the mode (Ask, Auto-edit or "
                         "YOLO), then offer a plan. Do not search for other tools. For a change request, investigate, "
                         "then present a concrete step-by-step plan for the user to approve. Questions are answered "
                         "normally.")
        pc = project_context(self.workspace)
        if pc:
            parts.append("# Project instructions (from workspace)\n" + pc)
        if self.depth == 0:
            persona = load_persona(meta.get("persona", ""))
            if persona:
                parts.append("# Persona\n" + persona)
            if meta.get("instructions"):
                parts.append("# Session instructions (from the user — follow them)\n" + meta["instructions"])
            kn = self._knowledge(meta.get("knowledge", []))
            if kn:
                parts.append("# Session knowledge\n" + kn)
            colls = meta.get("collections") or []
            if colls:
                from . import rag
                names = [f"- {c['name']} (id: {c['id']}, {c['n_docs']} documents){': ' + c['description'] if c['description'] else ''}"
                         for c in rag.list_collections() if c["id"] in colls]
                if names:
                    parts.append("# Knowledge bases attached to this session\n" + "\n".join(names) +
                                 "\nRelevant excerpts may be attached to the user's message as <knowledge>. Answer from them "
                                 "and cite sources as [n] (file name). If they are not enough, call knowledge_search with a "
                                 "better query. Say so when the knowledge base does not contain the answer.")
            if meta.get("notes"):
                parts.append("# Session notes (living; update with session_notes)\n" + meta["notes"])
            user_mem, mem = mem_entries("user"), mem_entries("memory")
            if user_mem or mem:
                parts.append("# Persistent memory\n" + ("## About the user\n- " + "\n- ".join(user_mem) + "\n" if user_mem else "")
                             + ("## Notes\n- " + "\n- ".join(mem) if mem else ""))
            from .plugins import agents as plugin_agents
            pa = plugin_agents()
            if pa:
                parts.append("# Extra subagent types (pass as delegate_task role)\n" +
                             "\n".join(f"- {a['name']}: {a['description'][:140]}" for a in list(pa.values())[:30]))
            sk = all_skills()
            if sk:
                lines = [f"- {s['name']}: {s['description'][:110]}" for s in list(sk.values())[:40]]
                parts.append("# Skills (load with skill_view before use)\n" + "\n".join(lines))
        deferred = self.deferred_names()
        if deferred:
            tools = self.all_tools()
            groups: dict[str, list[str]] = {}
            for n in sorted(deferred):
                srv = n.split("__")[1] if n.count("__") >= 2 else "other"
                groups.setdefault(srv, []).append(n.split("__")[-1])
            parts.append("# Deferred tools (load with tool_search before calling)\n" +
                         "\n".join(f"- {srv}: {', '.join(names)}" for srv, names in groups.items()))
        instr = [f"## {s.name}\n{s.instructions[:1500]}" for s in MANAGER.servers.values()
                 if s.status == "connected" and s.instructions]
        if instr and self.depth == 0:
            parts.append("# MCP server notes\n" + "\n".join(instr))
        return "\n\n".join(parts)

    async def _retrieve(self, umsg: dict, query: str, collections: list[str]):
        from . import rag
        try:
            await self.emit({"type": "status", "text": "Searching the knowledge base…"})
            rc = self.cfg.get("rag") or {}
            hits = await rag.search(query, collections, k=int(rc.get("k", 5)))
        except Exception as e:  # noqa: BLE001
            await self.emit({"type": "rag", "hits": [], "error": str(e)})
            return
        if hits:
            umsg["rag"] = rag.format_hits(hits, int(rc.get("max_chars", 9000)))
            umsg["rag_hits"] = [{"title": h["title"], "path": h["path"], "part": h["part"],
                                 "collection": h["collection"]} for h in hits]
        await self.emit({"type": "rag", "hits": umsg.get("rag_hits", [])})

    def _knowledge(self, items: list) -> str:
        out, budget = [], 8000
        for it in items:
            p = Path(it if isinstance(it, str) else it.get("path", ""))
            if not p.is_absolute():
                p = self.workspace / p
            if p.is_file():
                txt = p.read_text(encoding="utf-8", errors="replace")
                if len(txt) <= budget:
                    out.append(f"## {p}\n{txt}")
                    budget -= len(txt)
                else:
                    out.append(f"## {p}\n(large file, {len(txt)} chars — read_file it when relevant)")
            elif p.is_dir():
                out.append(f"## {p}\n(reference folder — explore with list_dir/grep when relevant)")
        return "\n\n".join(out)

    # ---------- history ----------
    def history(self) -> list[dict]:
        if self.depth > 0:
            return self.messages
        return store.get_messages(self.session_id)

    def _api_msgs(self, msgs: list[dict], trim_old_tools: bool) -> list[dict]:
        out = []
        n = len(msgs)
        pending_ids: list[str] = []
        for i, m in enumerate(msgs):
            if m["role"] != "tool" and pending_ids:  # repair interrupted tool calls
                out += [{"role": "tool", "tool_call_id": pid, "content": "Cancelled."} for pid in pending_ids]
                pending_ids = []
            if m["role"] == "assistant":
                a = {"role": "assistant", "content": m.get("content") or ""}
                if m.get("tool_calls"):
                    a["tool_calls"] = m["tool_calls"]
                    pending_ids = [tc["id"] for tc in m["tool_calls"]]
                out.append(a)
            elif m["role"] == "tool":
                if m.get("tool_call_id") not in pending_ids:
                    continue
                pending_ids.remove(m["tool_call_id"])
                c = m.get("content") or ""
                if trim_old_tools and i < n - 8 and len(c) > 1200:
                    c = c[:600] + f"\n… [old output trimmed, {len(c)} chars]"
                out.append({"role": "tool", "tool_call_id": m["tool_call_id"], "content": c})
            elif m["role"] == "user":
                c = m["content"]
                if m.get("rag"):
                    block = f"\n\n<knowledge>\n{m['rag']}\n</knowledge>"
                    c = c + block if isinstance(c, str) else [*c, {"type": "text", "text": block}]
                out.append({"role": "user", "content": c})
        if pending_ids:
            out += [{"role": "tool", "tool_call_id": pid, "content": "Cancelled."} for pid in pending_ids]
        return out

    async def build_context(self, tools_schema: list) -> list[dict]:
        llm = self.llm()
        ctx_len = llm.context_length
        meta = self.meta() if self.depth == 0 else {"compact_from": getattr(self, "_compact_from", 0),
                                                    "summary": getattr(self, "_summary", "")}
        msgs = self.history()
        start = meta.get("compact_from", 0)
        sys_msg = {"role": "system", "content": self.system_prompt()}

        def assemble(trim):
            body = self._api_msgs(msgs[start:], trim)
            pre = [sys_msg]
            if meta.get("summary"):
                pre.append({"role": "user", "content": "[Summary of earlier conversation]\n" + meta["summary"]})
                pre.append({"role": "assistant", "content": "Understood, continuing from the summary."})
            return pre + body

        budget = ctx_len * float(self.cfg.get("compact_at", 0.78)) - int(self.cfg.get("max_tokens", 4096))
        api = assemble(False)
        size = _est(api) + _est(tools_schema)
        if size > budget * 0.6:
            api = assemble(True)
            size = _est(api) + _est(tools_schema)
        if size > budget:
            await self.compact(msgs, start, meta.get("summary", ""))
            meta = self.meta() if self.depth == 0 else {"compact_from": self._compact_from, "summary": self._summary}
            start = meta["compact_from"]
            api = assemble(True)
        return api

    async def compact(self, msgs, start, prev_summary):
        keep = 6
        cut = len(msgs) - keep
        while cut > start and msgs[cut]["role"] == "tool":
            cut -= 1
        if cut <= start + 1:
            return
        await self.emit({"type": "status", "text": "Compacting context…"})
        chunk = self._api_msgs(msgs[start:cut], True)
        transcript = "\n".join(f"{m['role'].upper()}: {(m.get('content') or '')[:2000]}"
                               + (f" [calls: {', '.join(tc['function']['name'] + tc['function']['arguments'][:200] for tc in m.get('tool_calls', []))}]"
                                  if m.get("tool_calls") else "") for m in chunk)
        transcript = _truncate(transcript, 40000)
        prompt = ("Summarize this agent conversation so work can continue seamlessly. Keep: the user's goals and "
                  "instructions (verbatim if short), decisions, files created/changed (paths), commands and results "
                  "that matter, errors and fixes, current state, and next steps. Be dense; bullet points.\n\n"
                  + (f"PREVIOUS SUMMARY:\n{prev_summary}\n\n" if prev_summary else "") + "CONVERSATION:\n" + transcript)
        try:
            summary = await self.llm().simple("You write precise working-memory summaries.", prompt, max_tokens=1500)
        except LLMError:
            summary = (prev_summary + "\n" + _truncate(transcript, 3000)).strip()
        if self.depth == 0:
            store.update_session(self.session_id, meta={"compact_from": cut, "summary": summary})
        else:
            self._compact_from, self._summary = cut, summary
        await self.emit({"type": "compacted", "summary": summary})

    def _save(self, msg: dict, turn: int):
        if self.depth == 0:
            store.add_message(self.session_id, msg, turn)
        else:
            self.messages.append(msg)

    # ---------- permissions ----------
    async def permit(self, t: Tool, args: dict, ctx: ToolContext) -> tuple[bool, str]:
        root = self.root
        mode = root.setting("permission_mode")
        if t.risk in READ_RISKS or t.risk == "meta":
            return True, ""
        if mode == "plan":
            return False, "Plan mode is active: modifications are disabled. Present your plan instead."
        workspace_only = root.setting("file_scope") == "workspace"
        outside = False
        if t.risk == "write":
            p = ctx.resolve(str(args.get("path", ".")))
            outside = not ctx.inside(p)
            if outside and workspace_only:
                return False, (f"File access is limited to the working folder ({ctx.workspace}); {p} is outside it. "
                               "Work inside the folder, or ask the user to allow the whole machine.")
        if t.name in root.meta().get("always_allow", []):
            return True, ""
        reason = ""
        if t.risk == "exec" and mode in ("yolo", "auto_edit"):
            if mode == "yolo" and not workspace_only:
                return True, ""
            # Auto-edit, and YOLO limited to the folder: commands that stay in the folder run; others ask.
            confined, reason = self._command_confined(t, args, ctx)
            if confined:
                return True, ""
        elif mode == "yolo" and not (workspace_only and t.risk == "mcp"):
            return True, ""
        if mode == "auto_edit" and t.risk == "write" and not outside:
            return True, ""
        decision, feedback = await root.request_approval(t, args, self.label, outside, reason)
        if decision == "always":
            cur = root.meta().get("always_allow", [])
            store.update_session(root.session_id, meta={"always_allow": sorted(set(cur) | {t.name})})
            return True, ""
        if decision == "allow":
            return True, ""
        return False, "User denied this action." + (f" User says: {feedback}" if feedback else "")

    @staticmethod
    def _command_confined(t: Tool, args: dict, ctx: ToolContext) -> tuple[bool, str]:
        if t.name == "process_kill":
            return True, ""  # only stops a background process this agent started
        if t.name != "run_command":
            return False, ""
        from .cmdcheck import check
        cwd = ctx.resolve(str(args["cwd"])) if args.get("cwd") else None
        return check(str(args.get("command", "")), ctx.workspace, cwd)

    async def request_approval(self, t: Tool, args, label, outside, reason: str = "") -> tuple[str, str]:
        aid = uuid.uuid4().hex[:10]
        fut = asyncio.get_running_loop().create_future()
        self.pending[aid] = fut
        await self._emit({"type": "approval", "id": aid, "tool": t.name, "risk": t.risk, "args": args,
                          "agent": label, "outside_workspace": outside, "reason": reason})
        try:
            stop = asyncio.ensure_future(self.stop_event.wait())
            done, _ = await asyncio.wait([fut, stop], return_when=asyncio.FIRST_COMPLETED)
            stop.cancel()
            if fut in done:
                return fut.result()
            return "deny", "stopped"
        finally:
            self.pending.pop(aid, None)

    async def ask_user(self, question: str, options: list[str]) -> str:
        aid = uuid.uuid4().hex[:10]
        fut = asyncio.get_running_loop().create_future()
        self.pending[aid] = fut
        await self._emit({"type": "clarify", "id": aid, "question": question, "options": options})
        try:
            stop = asyncio.ensure_future(self.stop_event.wait())
            done, _ = await asyncio.wait([fut, stop], return_when=asyncio.FIRST_COMPLETED)
            stop.cancel()
            return fut.result()[1] if fut in done else "(no answer — user stopped the run)"
        finally:
            self.pending.pop(aid, None)

    def resolve(self, aid: str, decision: str, text: str = ""):
        f = self.pending.get(aid)
        if f and not f.done():
            f.set_result((decision, text))

    # ---------- execution ----------
    async def exec_tool(self, call: dict, ctx: ToolContext) -> tuple[str, bool]:
        name = call["function"]["name"]
        raw = call["function"].get("arguments") or "{}"
        tools = self.all_tools()
        t = tools.get(name)
        if t is None:
            hint = " It is deferred: call tool_search first." if name in self.deferred_names() else ""
            return f"Error: unknown tool '{name}'.{hint}", True
        try:
            args = json.loads(raw) if isinstance(raw, str) else raw
            if not isinstance(args, dict):
                raise ValueError("arguments must be a JSON object")
        except Exception as e:
            return f"Error: invalid JSON arguments ({e}). Resend the call with valid JSON.", True
        ok, why = await self.permit(t, args, ctx)
        if not ok:
            return why, True
        self._exec_start = time.time()  # the reported duration excludes time spent waiting for approval
        try:
            sig = inspect.signature(t.fn)
            if not any(p.kind == p.VAR_KEYWORD for p in sig.parameters.values()):
                unknown = set(args) - set(sig.parameters)
                for k in unknown:
                    args.pop(k)
            res = await t.fn(ctx, **args)
            return _truncate(str(res), int(self.cfg.get("tool_output_limit", 12000))), False
        except ToolError as e:
            return f"Error: {e}", True
        except TypeError as e:
            return f"Error: bad arguments for {name}: {e}", True
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            return f"Error: {type(e).__name__}: {e}", True

    async def run_turn(self, user_content, *, turn: int | None = None, display: str | None = None) -> str:
        """Run one user turn to completion. Returns the final assistant text."""
        if turn is None:
            turn = int(self.meta().get("turn", 0)) + 1
            if self.depth == 0:
                store.update_session(self.session_id, meta={"turn": turn})
        self.turn = turn
        umsg = {"role": "user", "content": user_content}
        if display:
            umsg["display"] = display
        request_text = user_content if isinstance(user_content, str) else " ".join(
            p.get("text", "") for p in user_content if isinstance(p, dict))
        if self.depth == 0:
            meta = self.meta()
            if meta.get("collections") and meta.get("rag_auto", True):
                await self._retrieve(umsg, display or request_text, meta["collections"])
        self._save(umsg, turn)
        verify_left = int(self.cfg.get("verify_rounds", 2))
        ctx = ToolContext(self.session_id, self.workspace, turn, self.emit, self, self.depth,
                          extra={"stop_event": self.stop_event, "changed": set()})
        final, n_calls, hinted = "", 0, False
        max_iter = int(self.cfg.get("max_iterations", 60)) if self.depth == 0 else 30
        for it in range(max_iter):
            if self.stop_event.is_set():
                break
            tools = self.active_tools()
            schema = [t.schema() for t in tools]
            api = await self.build_context(schema)
            llm = self.llm()
            await self.emit({"type": "assistant_start", "model": llm.model})

            async def on_delta(kind, s):
                await self.emit({"type": kind, "delta": s})

            try:
                r = await llm.complete(api, schema, float(self.cfg.get("temperature", 0.6)),
                                       int(self.cfg.get("max_tokens", 4096)), on_delta, self.stop_event)
            except LLMError as e:
                await self.emit({"type": "error", "text": str(e)})
                final = f"[model error] {e}"
                break
            if r["usage"].get("prompt_tokens"):
                self.last_prompt_tokens = r["usage"]["prompt_tokens"]
                await self.emit({"type": "usage", "prompt_tokens": r["usage"]["prompt_tokens"],
                                 "completion_tokens": r["usage"].get("completion_tokens", 0),
                                 "context_length": llm.context_length})
            msg = {"role": "assistant", "content": r["content"]}
            if r["reasoning"]:
                msg["reasoning"] = r["reasoning"]
            if r["tool_calls"]:
                msg["tool_calls"] = r["tool_calls"]
            self._save(msg, turn)
            await self.emit({"type": "assistant_end", "content": r["content"], "tool_calls": r["tool_calls"]})
            if not r["tool_calls"]:
                final = r["content"]
                if r["finish_reason"] == "length" and not final:
                    self._save({"role": "user", "content": "[Your output was cut off by the token limit. Continue, "
                                "being more concise; split large files into several edits.]"}, turn)
                    continue
                # ---- self-verification ----
                if (self.depth == 0 and self.setting("auto_verify") and verify_left > 0 and ctx.extra["changed"]
                        and not self.stop_event.is_set()):
                    verify_left -= 1
                    report = await self.verify(request_text, final, "", ctx)
                    if "VERDICT: FAIL" in report.upper():
                        self._save({"role": "user", "content": "[Automatic self-check FAILED — independent verifier "
                                    "report below. Fix every problem, re-verify, then give the final summary.]\n\n"
                                    + report}, turn)
                        continue
                break
            for call in r["tool_calls"]:
                if self.stop_event.is_set():
                    break
                n_calls += 1
                await self.emit({"type": "tool_call", "id": call["id"], "name": call["function"]["name"],
                                 "args": call["function"]["arguments"]})
                t0 = self._exec_start = time.time()
                out, err = await self.exec_tool(call, ctx)
                t0 = max(t0, self._exec_start)
                if n_calls >= 10 and not hinted and self.depth == 0:
                    hinted = True
                    out += ("\n\n[hint: this is a long task — keep session_notes current; if the workflow is "
                            "reusable, save it with skill_manage when done]")
                self._save({"role": "tool", "tool_call_id": call["id"], "name": call["function"]["name"],
                            "content": out, "is_error": err}, turn)
                await self.emit({"type": "tool_result", "id": call["id"], "name": call["function"]["name"],
                                 "output": out, "is_error": err, "ms": int((time.time() - t0) * 1000)})
        else:
            final = final or "[stopped: iteration limit reached]"
            await self.emit({"type": "error", "text": "Iteration limit reached"})
        if self.depth == 0 and ctx.extra["changed"]:
            await self.emit({"type": "files_changed", "turn": turn, "files": sorted(ctx.extra["changed"])})
        return final

    # ---------- orchestration ----------
    async def run_subagents(self, tasks: list[dict], ctx: ToolContext) -> list[str]:
        sem = asyncio.Semaphore(int(self.cfg.get("max_parallel_subagents", 2)))

        async def one(i, t):
            async with sem:
                role = t.get("role") or "worker"
                label = f"{role}-{i + 1}-{uuid.uuid4().hex[:4]}"
                sub = Agent(self.session_id, self._emit if self.depth == 0 else self.emit, depth=self.depth + 1,
                            role=role, workspace=str(self.workspace), parent=self, stop_event=self.stop_event,
                            label=label)
                await sub.emit({"type": "subagent_start", "goal": t["goal"]})
                prompt = t["goal"] + (f"\n\nContext:\n{t['context']}" if t.get("context") else "")
                try:
                    res = await sub.run_turn(prompt, turn=ctx.turn)
                    ctx.extra["changed"] |= sub_changed(sub)
                except Exception as e:  # noqa: BLE001
                    res = f"[subagent failed: {e}]"
                await sub.emit({"type": "subagent_end", "result": res})
                return res or "(no report)"

        def sub_changed(sub):
            return set(store.changed_files(self.session_id, ctx.turn)) if self.depth == 0 else set()

        return await asyncio.gather(*(one(i, t) for i, t in enumerate(tasks)))

    async def verify(self, request: str, claims: str, checks: str, ctx: ToolContext) -> str:
        changed = sorted(ctx.extra.get("changed", set())) or store.changed_files(self.session_id, ctx.turn)
        goal = (f"Verify this work independently.\n\nORIGINAL REQUEST:\n{request}\n\nAGENT'S CLAIMS / REPORT:\n"
                f"{claims}\n\nFILES CHANGED:\n" + ("\n".join(changed) or "(none recorded)") +
                (f"\n\nSUGGESTED CHECKS:\n{checks}" if checks else
                 "\n\nDecide yourself which checks prove it works (run tests, execute the script, inspect output)."))
        await self.emit({"type": "verify_start"})
        [report] = await self.run_subagents([{"goal": goal, "role": "verifier"}], ctx)
        passed = "VERDICT: PASS" in report.upper()
        await self.emit({"type": "verify_end", "passed": passed, "report": report})
        return report
