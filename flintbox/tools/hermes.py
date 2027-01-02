"""Hermes-style capabilities: persistent memory, skills (self-improving), session search, todos, session notes,
clarifying questions and on-demand tool loading."""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import sys
from pathlib import Path

from . import ToolContext, ToolError, tool
from .. import config, store
from ..config import MEMORY_DIR, SKILLS_DIR

MEM_LIMITS = {"memory": 2200, "user": 1400}
SEP = "\n§\n"


# ---------------- memory ----------------
def mem_path(target: str) -> Path:
    return MEMORY_DIR / ("USER.md" if target == "user" else "MEMORY.md")


def mem_entries(target: str) -> list[str]:
    from .fs import text_of
    t = text_of(mem_path(target)) if mem_path(target).exists() else ""
    return [e.strip() for e in t.split(SEP) if e.strip()]


@tool("memory", "Persistent memory across ALL sessions. target='user' for facts about the user (preferences, "
      "background, style); target='memory' for durable notes about environment, projects, lessons learned. "
      "Keep entries short and factual. Actions: add, replace (old_text -> content), remove (old_text).",
      {"properties": {"action": {"type": "string", "enum": ["add", "replace", "remove"]},
                      "target": {"type": "string", "enum": ["memory", "user"]},
                      "content": {"type": "string"}, "old_text": {"type": "string"}},
       "required": ["action", "target"]}, risk="meta", toolset="memory")
async def memory(ctx: ToolContext, action: str, target: str, content: str = "", old_text: str = ""):
    entries = mem_entries(target)
    if action == "add":
        if not content.strip():
            raise ToolError("content required")
        if any(content.strip() == e for e in entries):
            return "Already stored."
        entries.append(content.strip())
    else:
        idx = [i for i, e in enumerate(entries) if old_text and old_text in e]
        if not idx:
            raise ToolError("old_text not found in memory. Current entries:\n" + "\n".join(entries))
        if action == "remove":
            entries.pop(idx[0])
        else:
            entries[idx[0]] = content.strip()
    text = SEP.join(entries)
    limit = MEM_LIMITS[target]
    if len(text) > limit:
        raise ToolError(f"Memory '{target}' would be {len(text)} chars (limit {limit}). Consolidate: replace or "
                        f"remove older entries first.")
    mem_path(target).write_text(text, encoding="utf-8")
    await ctx.emit({"type": "memory_updated", "target": target})
    return f"Memory '{target}' updated ({len(text)}/{limit} chars)."


# ---------------- skills ----------------
def parse_frontmatter(text: str) -> tuple[dict, str]:
    from ..plugins import _fm
    return _fm(text)


def skill_roots() -> list[tuple[Path, bool]]:
    roots = [(SKILLS_DIR, True)]
    for d in config.load().get("skill_dirs", []):
        p = Path(d).expanduser()
        if p.exists():
            roots.append((p, False))
    return roots


def delete_own(skill: str) -> bool:
    """Delete one of the user's own skills: its folder, its .md file, or the name of its folder. False: there is no such skill."""
    want = os.path.normcase(os.path.abspath(SKILLS_DIR / skill))
    for f in [*SKILLS_DIR.glob("*/SKILL.md"), *SKILLS_DIR.glob("*/*/SKILL.md"), *SKILLS_DIR.glob("*.md")]:
        p = f.parent if f.name == "SKILL.md" and f.parent != SKILLS_DIR else f
        if os.path.normcase(os.path.abspath(p)) == want:
            if p.is_symlink():  # only the link, not what it leads to
                p.unlink()
            elif getattr(p.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT and p.is_dir():  # the same as a Windows junction
                p.rmdir()
            elif p.is_dir():
                shutil.rmtree(p, **{"onexc" if sys.version_info >= (3, 12) else "onerror": _writable})
            else:
                p.unlink()
            return True
    return False


def _writable(fn, path, _error):
    """Files of a git repository are read-only, which Windows does not delete."""
    if fn not in (os.unlink, os.rmdir):
        raise  # noqa: PLE0704 - called while the error is handled
    os.chmod(path, 0o700)
    fn(path)


def all_skills() -> dict[str, dict]:
    out: dict[str, dict] = {}
    from ..plugins import plugin_skill_roots
    for pname, root in plugin_skill_roots():
        for f in root.glob("*/SKILL.md"):
            meta, body = parse_frontmatter(f.read_text(encoding="utf-8-sig", errors="replace"))
            name = f"{pname}:{meta.get('name') or f.parent.name}"
            out[name] = {"name": name, "description": meta.get("description", body[:120].replace("\n", " ")),
                         "path": str(f), "own": False, "plugin": pname}
    for root, own in skill_roots():
        for f in list(root.glob("*/SKILL.md")) + list(root.glob("*/*/SKILL.md")) + list(root.glob("*.md")):
            try:
                meta, body = parse_frontmatter(f.read_text(encoding="utf-8-sig", errors="replace"))
            except OSError:
                continue
            name = meta.get("name") or (f.parent.name if f.name == "SKILL.md" else f.stem)
            if name in out:
                continue
            out[name] = {"name": name, "description": meta.get("description", body[:120].replace("\n", " ")),
                         "path": str(f), "own": own}
    return out


@tool("skill_view", "Load a skill's full instructions (and optionally one of its supporting files). "
      "Always load a relevant skill before starting a task it covers.",
      {"properties": {"name": {"type": "string"}, "file": {"type": "string"}}, "required": ["name"]},
      toolset="skills")
async def skill_view(ctx: ToolContext, name: str, file: str = ""):
    s = all_skills().get(name)
    if not s:
        raise ToolError(f"No skill '{name}'. Available: {', '.join(all_skills())}")
    p = Path(s["path"])
    if file:
        fp = (p.parent / file).resolve()
        if p.parent.resolve() not in fp.parents:
            raise ToolError("file must be inside the skill directory")
        return fp.read_text(encoding="utf-8", errors="replace")[:20000]
    txt = p.read_text(encoding="utf-8", errors="replace")
    extras = [str(x.relative_to(p.parent)) for x in p.parent.rglob("*") if x.is_file() and x != p] \
        if p.name == "SKILL.md" else []
    return txt[:20000] + (f"\n\n[Supporting files: {', '.join(extras[:40])}]" if extras else "")


@tool("skill_manage", "Create or improve your own reusable skills (procedural memory). After finishing a complex "
      "task (5+ steps) or discovering a non-obvious workflow, save it as a skill. Actions: create (name, description, "
      "content), patch (name, old_text, new_text), delete (name).",
      {"properties": {"action": {"type": "string", "enum": ["create", "patch", "delete"]},
                      "name": {"type": "string", "description": "kebab-case"},
                      "description": {"type": "string", "description": "when to use this skill (one line)"},
                      "content": {"type": "string", "description": "markdown body: steps, commands, pitfalls"},
                      "old_text": {"type": "string"}, "new_text": {"type": "string"}},
       "required": ["action", "name"]}, risk="meta", toolset="skills")
async def skill_manage(ctx: ToolContext, action: str, name: str, description: str = "", content: str = "",
                       old_text: str = "", new_text: str = ""):
    name = re.sub(r"[^a-z0-9\-]+", "-", name.lower()).strip("-")
    if not name:  # an empty name would point at the skills folder itself (delete would remove every skill)
        raise ToolError("name required: a kebab-case skill name")
    d = SKILLS_DIR / name
    f = d / "SKILL.md"
    if action == "create":
        if not description or not content:
            raise ToolError("description and content required")
        d.mkdir(parents=True, exist_ok=True)
        f.write_text(f"---\nname: {name}\ndescription: {description}\n---\n\n{content.strip()}\n", encoding="utf-8")
        await ctx.emit({"type": "skills_updated"})
        return f"Skill '{name}' saved."
    if not f.exists():
        raise ToolError(f"Own skill '{name}' not found (only skills in {SKILLS_DIR} are editable)")
    if action == "delete":
        shutil.rmtree(d)
        await ctx.emit({"type": "skills_updated"})
        return f"Skill '{name}' deleted."
    if not old_text:
        raise ToolError("old_text is empty. Give the text of the skill to replace; to write all of it anew use action=create.")
    txt = f.read_text(encoding="utf-8")
    if old_text not in txt:
        raise ToolError("old_text not found in skill")
    f.write_text(txt.replace(old_text, new_text, 1), encoding="utf-8")
    await ctx.emit({"type": "skills_updated"})
    return f"Skill '{name}' patched."


# ---------------- session search ----------------
@tool("session_search", "Full-text search over ALL past conversations (to recall earlier work, decisions, code).",
      {"properties": {"query": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["query"]},
      toolset="memory")
async def session_search(ctx: ToolContext, query: str, limit: int = 10):
    hits = store.search(query, limit=int(limit or 10), exclude=ctx.session_id)
    if not hits:
        return "No matches in past sessions."
    return "\n".join(f"- [{h['title']}] (session {h['session_id']}): {h['snip']}" for h in hits)


# ---------------- todos / notes / clarify ----------------
@tool("todo_write", "Maintain the task plan shown to the user. Send the FULL list every time. Exactly one item "
      "should be in_progress while working. Use for any task with 3+ steps.",
      {"properties": {"todos": {"type": "array", "items": {"type": "object", "properties": {
          "content": {"type": "string"}, "status": {"type": "string", "enum": ["pending", "in_progress", "done"]}},
          "required": ["content", "status"]}}}, "required": ["todos"]}, risk="meta", toolset="core")
async def todo_write(ctx: ToolContext, todos: list):
    if isinstance(todos, str):
        todos = json.loads(todos)
    todos = [{"content": t, "status": "pending"} if isinstance(t, str) else t for t in todos]
    if any(not isinstance(t, dict) or not t.get("content") for t in todos):
        raise ToolError("Every step is an object with \"content\" and \"status\" (pending, in_progress or done).")
    if ctx.depth == 0:
        store.update_session(ctx.session_id, meta={"todos": todos})
    await ctx.emit({"type": "todo", "todos": todos})
    left = sum(1 for t in todos if t.get("status") != "done")
    return f"Plan updated ({left} open)."


@tool("session_notes", "Read or update this session's living notes: key facts, decisions, constraints and progress "
      "that must survive context compaction. They are injected into every turn. action: get | set | append.",
      {"properties": {"action": {"type": "string", "enum": ["get", "set", "append"]}, "content": {"type": "string"}},
       "required": ["action"]}, risk="meta", toolset="memory")
async def session_notes(ctx: ToolContext, action: str, content: str = ""):
    s = store.get_session(ctx.session_id)
    notes = s["meta"].get("notes", "") if s else ""
    if action == "get":
        return notes or "(empty)"
    notes = content if action == "set" else (notes + "\n" + content).strip()
    if len(notes) > 4000:
        raise ToolError("Notes too long (>4000 chars); condense with action=set")
    store.update_session(ctx.session_id, meta={"notes": notes})
    await ctx.emit({"type": "notes", "notes": notes})
    return "Session notes updated."


@tool("ask_user", "Ask the user a clarifying question when a decision is genuinely theirs. Optionally offer choices.",
      {"properties": {"question": {"type": "string"}, "options": {"type": "array", "items": {"type": "string"}}},
       "required": ["question"]}, risk="meta", toolset="core")
async def ask_user(ctx: ToolContext, question: str, options: list | None = None):
    if ctx.depth > 0:
        raise ToolError("Subagents cannot ask the user; make a reasonable assumption and state it.")
    ans = await ctx.agent.ask_user(question, options or [])
    return f"User answered: {ans}"


@tool("mcp_tool_help", "Read the full description of an MCP tool whose description is marked as shortened: the whole text, "
      "or one of its sections.",
      {"properties": {"tool": {"type": "string", "description": "the tool's full name, mcp__…"},
                      "section": {"type": "string", "description": "a section named in the shortened description"},
                      "offset": {"type": "integer", "description": "start at this character (for the next part)"}},
       "required": ["tool"]}, toolset="core")
async def mcp_tool_help(ctx: ToolContext, tool: str, section: str = "", offset: int = 0):
    from .. import mcp_notes
    tools = {n: t for n, t in ctx.agent.all_tools().items() if n.startswith("mcp__")}
    t = tools.get(tool) or next((t for n, t in tools.items() if n.split("__")[-1] == tool), None)
    if not t:
        raise ToolError(f"No MCP tool named {tool!r}")
    return mcp_notes.read(t.manual or t.description, section, offset)


@tool("tool_search", "Load additional (deferred) tools by keyword, e.g. 'github issues' or 'select:name1,name2'. "
      "Loaded tools become callable from your next step.",
      {"properties": {"query": {"type": "string"}}, "required": ["query"]}, toolset="core")
async def tool_search(ctx: ToolContext, query: str):
    return await ctx.agent.tool_search(query)
