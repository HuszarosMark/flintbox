"""Filesystem tools: read, write, edit, list, glob, grep."""
from __future__ import annotations

import asyncio
import fnmatch
import os
import re
import shutil

from . import ToolContext, ToolError, tool
from .. import store

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".next", ".idea", ".mypy_cache"}


def _checkpoint(ctx: ToolContext, p):
    store.checkpoint(ctx.session_id, ctx.turn, p)
    ctx.extra.setdefault("changed", set()).add(str(p))


@tool("read_file", "Read a text file. Returns numbered lines. Use offset/limit (1-based line numbers) for big files.",
      {"properties": {"path": {"type": "string"}, "offset": {"type": "integer", "description": "first line, 1-based"},
                      "limit": {"type": "integer", "description": "max lines (default 400)"}}, "required": ["path"]})
async def read_file(ctx: ToolContext, path: str, offset: int = 1, limit: int = 400):
    if path.startswith("incognito:/") and store.is_private(ctx.session_id):  # an attachment that is only in memory
        text = store.attachment(ctx.session_id, path.removeprefix("incognito:/"))
        if text is None:
            raise ToolError(f"File not found: {path}")
        lines = text.splitlines()
    else:
        p = ctx.resolve(path)
        if not p.exists():
            raise ToolError(f"File not found: {p}")
        if p.is_dir():
            raise ToolError(f"{p} is a directory; use list_dir")
        raw = p.read_bytes()
        if b"\0" in raw[:4096]:
            return f"[binary file, {len(raw)} bytes]"
        lines = raw.decode("utf-8", "replace").splitlines()
    offset = max(1, int(offset or 1))
    limit = max(1, int(limit or 400))
    chunk = lines[offset - 1: offset - 1 + limit]
    out = "\n".join(f"{i:>5}\t{line}" for i, line in enumerate(chunk, offset))
    if offset - 1 + limit < len(lines):
        out += f"\n… ({len(lines)} lines total; continue with offset={offset + limit})"
    return out or "(empty file)"


@tool("write_file", "Create or overwrite a file with the full content.",
      {"properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]},
      risk="write")
async def write_file(ctx: ToolContext, path: str, content: str):
    from ..guard import unbreak
    content = unbreak(content)  # chat-template tokens the guard spaced out when the model read them
    p = ctx.resolve(path)
    _checkpoint(ctx, p)
    p.parent.mkdir(parents=True, exist_ok=True)
    existed = p.exists()
    p.write_text(content, encoding="utf-8", newline="")
    return f"{'Overwrote' if existed else 'Created'} {p} ({len(content.splitlines())} lines)"


@tool("edit_file", "Replace an exact text snippet in a file. old_text must match exactly once (include surrounding "
      "lines to make it unique) unless replace_all is true. Read the file first.",
      {"properties": {"path": {"type": "string"}, "old_text": {"type": "string"}, "new_text": {"type": "string"},
                      "replace_all": {"type": "boolean"}}, "required": ["path", "old_text", "new_text"]},
      risk="write")
async def edit_file(ctx: ToolContext, path: str, old_text: str, new_text: str, replace_all: bool = False):
    from ..guard import unbreak
    old_text, new_text = unbreak(old_text), unbreak(new_text)
    p = ctx.resolve(path)
    if not p.exists():
        raise ToolError(f"File not found: {p}")
    text = p.read_text(encoding="utf-8", errors="replace")
    n = text.count(old_text)
    if n == 0:
        # tolerate CRLF / trailing-whitespace differences
        norm = lambda s: "\n".join(l.rstrip() for l in s.replace("\r\n", "\n").split("\n"))
        if norm(old_text) in norm(text):
            text, old_text = norm(text), norm(old_text)
            n = text.count(old_text)
        else:
            raise ToolError("old_text not found. Re-read the file and copy the exact text.")
    if n > 1 and not replace_all:
        raise ToolError(f"old_text occurs {n} times; add more context or set replace_all=true")
    _checkpoint(ctx, p)
    p.write_text(text.replace(old_text, new_text) if replace_all else text.replace(old_text, new_text, 1),
                 encoding="utf-8", newline="")
    return f"Edited {p} ({n if replace_all else 1} replacement{'s' if replace_all and n > 1 else ''})"


@tool("list_dir", "List a directory as a tree (default depth 2).",
      {"properties": {"path": {"type": "string"}, "depth": {"type": "integer"}}})
async def list_dir(ctx: ToolContext, path: str = ".", depth: int = 2):
    root = ctx.resolve(path)
    if not root.is_dir():
        raise ToolError(f"Not a directory: {root}")
    lines, count = [str(root)], 0

    def walk(d, prefix, lvl):
        nonlocal count
        try:
            entries = sorted(d.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower()))
        except PermissionError:
            return
        for e in entries:
            if count > 400:
                return
            count += 1
            if e.is_dir():
                lines.append(f"{prefix}{e.name}/")
                if lvl < depth and e.name not in SKIP_DIRS:
                    walk(e, prefix + "  ", lvl + 1)
            else:
                try:
                    sz = e.stat().st_size
                except OSError:
                    sz = 0
                lines.append(f"{prefix}{e.name}  ({sz:,} B)")

    walk(root, "  ", 1)
    if count > 400:
        lines.append("… (truncated)")
    return "\n".join(lines)


@tool("glob", "Find files by glob pattern, e.g. '**/*.py'. Returns paths relative to the search root.",
      {"properties": {"pattern": {"type": "string"}, "path": {"type": "string"}}, "required": ["pattern"]})
async def glob_tool(ctx: ToolContext, pattern: str, path: str = "."):
    root = ctx.resolve(path)
    out = []
    for dp, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            rel = os.path.relpath(os.path.join(dp, f), root).replace("\\", "/")
            if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(f, pattern):
                out.append(rel)
                if len(out) >= 300:
                    return "\n".join(out) + "\n… (truncated at 300)"
    return "\n".join(out) or "No matches."


def _without_secrets(lines: list[str], root) -> tuple[list[str], int]:
    """Drop matches in files that need the user's OK, unless the search was aimed at such a place (and so was approved)."""
    from .. import config, guard, policy
    if policy.guard_level((config.load().get("security") or {}).get("injection_guard", "strict")) == "off" \
            or guard.sensitive_path(root) or root.is_file():
        return lines, 0
    known: dict[str, bool] = {}
    keep = []
    for line in lines:
        m = re.match(r"((?:[A-Za-z]:)?[^:]*):\d+:", line)
        f = m.group(1) if m else ""
        if f not in known:
            known[f] = bool(f and guard.sensitive_path(f))
        if not known[f]:
            keep.append(line)
    return keep, len(lines) - len(keep)


@tool("grep", "Search file contents with a regex. Returns file:line: text.",
      {"properties": {"pattern": {"type": "string"}, "path": {"type": "string"},
                      "glob": {"type": "string", "description": "file filter, e.g. *.py"},
                      "ignore_case": {"type": "boolean"}}, "required": ["pattern"]})
async def grep(ctx: ToolContext, pattern: str, path: str = ".", glob: str = "", ignore_case: bool = False):
    root = ctx.resolve(path)
    rg = shutil.which("rg")
    if rg:
        args = [rg, "-n", "--no-heading", "-M", "300", "--max-count", "50"]
        if ignore_case:
            args.append("-i")
        if glob:
            args += ["-g", glob]
        args += ["-e", pattern, str(root)]
        proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.PIPE)
        out, _ = await proc.communicate()
        lines = out.decode("utf-8", "replace").splitlines()
    else:
        rx = re.compile(pattern, re.I if ignore_case else 0)
        lines = []

        def scan():
            files = [root] if root.is_file() else None
            if files is None:
                files = []
                for dp, dirs, fs in os.walk(root):
                    dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
                    files += [os.path.join(dp, f) for f in fs if not glob or fnmatch.fnmatch(f, glob)]
            for f in files:
                try:
                    with open(f, encoding="utf-8", errors="strict") as fh:
                        for i, line in enumerate(fh, 1):
                            if rx.search(line):
                                lines.append(f"{f}:{i}: {line.rstrip()[:300]}")
                                if len(lines) >= 300:
                                    return
                except (UnicodeDecodeError, OSError):
                    continue

        await asyncio.to_thread(scan)
    lines, left = _without_secrets(lines, root)
    if left:
        left = (f"\n[{left} matches left out: they are in files that hold keys or private data. To search one, name the file; "
                "the user is asked.]")
    if not lines:
        return "No matches." + (left or "")
    more = f"\n… ({len(lines) - 300} more)" if len(lines) > 300 else ""
    return "\n".join(lines[:300]) + more + (left or "")
