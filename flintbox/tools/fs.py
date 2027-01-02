"""Filesystem tools: read, write, edit, list, glob, grep."""
from __future__ import annotations

import asyncio
import fnmatch
import os
import re
import shutil
import threading

from . import ToolContext, ToolError, tool
from .. import store

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".next", ".idea", ".mypy_cache"}


def decode(raw: bytes) -> tuple[str, str]:
    """(text, encoding) of a text file, so that writing it back with this encoding gives the same bytes. Line ends stay."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace"), "utf-16"
    if raw[:3] == b"\xef\xbb\xbf":
        return raw[3:].decode("utf-8", "replace"), "utf-8-sig"
    for enc in ("utf-8", "cp1250"):  # older Windows files; cp1250 has the Hungarian ő and ű
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1"), "latin-1"


def text_of(p) -> str:
    """A text file that Flintbox reads for itself, in the encoding it has, with \\n as line end. An older editor may have saved it."""
    return decode(p.read_bytes())[0].replace("\r\n", "\n")


def _part(p, offset: int, limit: int) -> tuple[list[str], int, bool]:
    """(the lines asked for, how many the file has, is that all of them?); [] and -1: not a text file. Of a file above 20 MB
    only the lines up to there are read, never the whole of it at once."""
    with open(p, "rb") as fh:
        head = fh.read(4096)
        if b"\0" in head and head[:2] not in (b"\xff\xfe", b"\xfe\xff"):
            return [], -1, True
        if p.stat().st_size <= 20 << 20:
            lines = decode(head + fh.read())[0].splitlines()
            return lines[offset - 1:offset - 1 + limit], len(lines), True
        head += fh.read(1 << 20)
    enc = decode(head[:head.rfind(b"\n") + 1] or head)[1]
    out, n = [], 0
    with open(p, encoding=enc, errors="replace") as fh:
        while line := fh.readline(100_000):  # a file without line breaks comes in pieces
            n += 1
            if n >= offset + limit:
                return out, n, False
            if n >= offset:
                out.append(line.rstrip("\n"))
    return out, n, True


def _bytes(text: str, enc: str, p) -> bytes:
    """Encoded before the file is opened for writing: what cannot be written must not empty the file."""
    try:
        return text.encode(enc)
    except UnicodeEncodeError as e:
        bad = e.object[e.start:e.end][:10]
        if any(0xD800 <= ord(c) < 0xE000 for c in bad):
            raise ToolError("The text holds half of a surrogate pair (a broken emoji). Send the call again without it.") from None
        raise ToolError(f"{p.name} is stored as {enc}, which has no {bad!r}. Use other characters, or write the whole file "
                        "with write_file, which stores it as UTF-8.") from None


def _find(text: str, old: str) -> list[tuple[int, int]]:
    """Where `old` is in `text`: exactly, else with other line ends, spaces at line ends or characters that do not show
    (the guard takes them out of what the model reads)."""
    from ..guard import _INVISIBLE
    if old in text:
        return [(m.start(), m.end()) for m in re.finditer(re.escape(old), text)]
    lines = [ln.rstrip() for ln in old.replace("\r\n", "\n").split("\n")]
    if not any(lines):
        return []
    hidden = f"(?:{_INVISIBLE.pattern})*"
    end = r"(?=\s|\Z)" if lines[-1] and old[-1:].isspace() else ""  # "x = 1 " is not the beginning of "x = 10"
    plain = r"[ \t]*\r?\n".join(re.escape(ln) for ln in lines) + end
    if found := [m.span() for m in re.finditer(plain, text)]:
        return found
    loose = r"[ \t]*\r?\n".join(hidden.join(re.escape(c) for c in ln) for ln in lines) + end
    return [m.span() for m in re.finditer(loose, text)] if _INVISIBLE.search(text) and len(old) < 20_000 else []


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
        got = lambda a, n: (lines[a - 1:a - 1 + n], len(lines), True)  # noqa: E731
    else:
        p = ctx.resolve(path)
        if not p.exists():
            raise ToolError(f"File not found: {p}")
        if p.is_dir():
            raise ToolError(f"{p} is a directory; use list_dir")
        got = lambda a, n: _part(p, a, n)  # noqa: E731
    offset = max(1, int(offset or 1))
    limit = max(1, int(limit or 400))
    chunk, total, whole = await asyncio.to_thread(got, offset, limit)
    if total < 0:
        return f"[binary file, {p.stat().st_size} bytes]"
    out = "\n".join(f"{i:>5}\t{line}" for i, line in enumerate(chunk, offset))
    if offset - 1 + limit < total:
        out += f"\n… ({f'{total} lines total' if whole else 'a big file, more lines follow'}; continue with offset={offset + limit})"
    return out or "(empty file)"


@tool("write_file", "Create or overwrite a file with the full content.",
      {"properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]},
      risk="write")
async def write_file(ctx: ToolContext, path: str, content: str):
    from ..guard import unbreak
    content = unbreak(content)  # chat-template tokens the guard spaced out when the model read them
    p = ctx.resolve(path)
    if p.is_dir():
        raise ToolError(f"{p} is a folder. Give the path of a file.")
    data, existed = _bytes(content, "utf-8", p), p.exists()
    _checkpoint(ctx, p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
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
    if p.is_dir():
        raise ToolError(f"{p} is a folder. Give the path of a file.")
    if not old_text:
        raise ToolError("old_text is empty. Give the text to replace, or use write_file for a new file.")
    raw = p.read_bytes()
    text, enc = decode(raw)
    if "\ufffd" in text:  # from the file itself, or for bytes that are no characters in its encoding?
        try:
            raw.decode(enc)
        except UnicodeDecodeError as e:
            line = raw.count(b"\n", 0, e.start) + 1
            raise ToolError(f"{p.name} is marked as {'UTF-8' if enc == 'utf-8-sig' else 'UTF-16'}, but holds bytes of another encoding (the first ones in line {line}). Editing "
                            "it would destroy them, so nothing was changed. Convert the file with a command first, or ask the user.") from None
    found = _find(text, old_text)
    n = len(found)
    if n == 0:
        raise ToolError("old_text not found. Re-read the file and copy the exact text.")
    if n > 1 and not replace_all:
        raise ToolError(f"old_text occurs {n} times; add more context or set replace_all=true")
    if "\r\n" in text:  # the file keeps its line ends
        new_text = re.sub(r"\r?\n", "\r\n", new_text)
    out, at = [], 0
    for a, b in found if replace_all else found[:1]:
        out += [text[at:a], new_text]
        at = b
    data = _bytes("".join(out) + text[at:], enc, p)
    _checkpoint(ctx, p)
    p.write_bytes(data)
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


def _globs(pattern: str) -> set[str]:
    """The patterns for fnmatch behind one with "**/" and {a,b}: "**/" also stands for no folder at all."""
    pattern = pattern.replace("\\", "/").removeprefix("./")
    if m := re.search(r"\{([^{}]*,[^{}]*)\}", pattern):
        return set().union(*(_globs(pattern[:m.start()] + x + pattern[m.end():]) for x in m[1].split(",")))
    return {pattern, pattern.replace("**/", "")}


def _fits(rel: str, patterns: set[str]) -> bool:
    name = rel.rpartition("/")[2]
    return any(fnmatch.fnmatch(rel, x) or fnmatch.fnmatch(name, x) for x in patterns)


@tool("glob", "Find files by glob pattern, e.g. '**/*.py'. Returns paths relative to the search root.",
      {"properties": {"pattern": {"type": "string"}, "path": {"type": "string"}}, "required": ["pattern"]})
async def glob_tool(ctx: ToolContext, pattern: str, path: str = "."):
    root = ctx.resolve(path)
    patterns = _globs(pattern)

    def find() -> str:
        out = []
        for dp, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for f in files:
                rel = os.path.relpath(os.path.join(dp, f), root).replace("\\", "/")
                if _fits(rel, patterns):
                    out.append(rel)
                    if len(out) >= 300:
                        return "\n".join(out) + "\n… (truncated at 300)"
        return "\n".join(out) or "No matches."
    return await asyncio.to_thread(find)


PER_FILE = 50
BIG = 20 << 20  # without ripgrep a file above this is searched only when it is named


def _lines_of(f, size: int):
    """The lines of a text file; none when it is not one. A big file is read piece by piece, never the whole of it at once."""
    with open(f, "rb") as fh:
        head = fh.read(4096)
        if b"\0" in head and head[:2] not in (b"\xff\xfe", b"\xfe\xff"):
            return
        if size <= BIG:
            yield from enumerate(decode(head + fh.read())[0].splitlines(), 1)
            return
        head += fh.read(1 << 20)
    n = 1
    with open(f, encoding=decode(head[:head.rfind(b"\n") + 1] or head)[1], errors="replace") as fh:
        while piece := fh.readline(1 << 20):  # a file without line breaks comes in pieces
            yield n, piece
            n += piece.endswith("\n")


def _first(lines: list[str]) -> list[str]:
    """The first matches of every file, and a word where there are more."""
    out, n = [], {}
    for ln in lines:
        m = re.match(r"((?:[A-Za-z]:)?[^:]*):\d+:", ln)
        f = m.group(1) if m else ""
        n[f] = n.get(f, 0) + 1
        if not f or n[f] <= PER_FILE:
            out.append(ln)
        elif n[f] == PER_FILE + 1:
            out.append(f"{f}: … (more matches in this file; search it alone or with a narrower pattern)")
    return out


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
    most = 301 if root.is_file() else PER_FILE + 1  # of one file; more than 300 lines are never shown
    cut, big = False, []
    rg = shutil.which("rg")
    if rg:
        args = [rg, "-n", "--no-heading", "-M", "300", "--max-count", str(most)]
        if ignore_case:
            args.append("-i")
        if glob:
            args += ["-g", glob.replace("\\", "/").removeprefix("./")]
        inside = root.is_dir()  # ripgrep reads filters with a folder in them from where it runs
        args += ["-e", pattern, "." if inside else str(root)]
        proc = await asyncio.create_subprocess_exec(*args, cwd=str(root) if inside else None, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.PIPE)
        out, err = await proc.communicate()
        lines = out.decode("utf-8", "replace").splitlines()
        if not pattern.isascii() and proc.returncode != 2:  # accented words in files of older Windows programs
            proc = await asyncio.create_subprocess_exec(args[0], "--encoding", "windows-1250", *args[1:], cwd=str(root) if inside else None,
                                                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            known = {ln.split(":", 1)[0] for ln in lines}
            lines += [ln for ln in (await proc.communicate())[0].decode("utf-8", "replace").splitlines() if ln.split(":", 1)[0] not in known]
        if inside:
            lines = [str(root).rstrip("\\/") + os.sep + ln[2:] if ln[:2] in ("./", ".\\") else ln for ln in lines]
        if proc.returncode == 2 and not lines and (why := err.decode("utf-8", "replace").strip()):  # e.g. a mistake in the pattern
            raise ToolError(f"The search failed: {why[:600]}")
    else:
        try:
            rx = re.compile(pattern, re.I if ignore_case else 0)
        except re.error as e:
            raise ToolError(f"The search failed: the pattern {pattern!r} is not a valid regular expression: {e}") from e
        lines = []

        wanted, stopped = _globs(glob), threading.Event()

        def scan() -> bool:
            """False: it ended before all files were read."""
            files = [root] if root.is_file() else None
            if files is None:
                files = []
                for dp, dirs, fs in os.walk(root):
                    dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
                    files += [x for f in fs if (x := os.path.join(dp, f)) and (not glob or _fits(os.path.relpath(x, root).replace("\\", "/"), wanted))]
            for f in files:
                n = 0
                try:
                    size = os.path.getsize(f)
                    if size > BIG and f != root:
                        if next(_lines_of(f, size), None):
                            big.append(f"{f}:0:")
                        continue
                    for i, line in _lines_of(f, size):
                        if stopped.is_set():
                            return False
                        if rx.search(line):
                            lines.append(f"{f}:{i}: {line.rstrip()[:300]}")
                            n += 1
                            if len(lines) > 300:
                                return False
                            if n >= most:
                                break
                except OSError:
                    continue
            return True

        try:
            cut = not await asyncio.to_thread(scan)
        finally:
            stopped.set()  # after Stop the thread does not go on reading
    lines, left = _without_secrets(lines, root)
    if not root.is_file():
        lines = _first(lines)
    if left:
        left = (f"\n[{left} matches left out: they are in files that hold keys or private data. To search one, name the file; "
                "the user is asked.]")
    if big:
        names = [x[:-3] for x in _without_secrets(big, root)[0]]
        left = (left or "") + (f"\n[Not searched, above {BIG >> 20} MB: {len(big)} of the files. To search one, name it as the path: "
                               + ", ".join(names[:10]) + (" …" if len(big) > len(names[:10]) else "") + "]")
    if not lines:
        return "No matches." + (left or "")
    more = "\n… (more matches; use a narrower pattern or folder)" if len(lines) > 300 or cut else ""
    return "\n".join(lines[:300]) + more + (left or "")
