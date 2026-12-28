"""Shell execution (PowerShell on Windows, bash elsewhere) with background process management."""
from __future__ import annotations

import asyncio
import shutil
import subprocess
import time
import uuid

from . import ToolContext, ToolError, tool
from .. import config, guard, store
from ..config import IS_WIN, LOGS_DIR

PROCS: dict[str, dict] = {}


# PowerShell reports every failed program as 1; pytest's 5 or robocopy's 3 say more
# (not with `exit`: it drops the table PowerShell is still holding back)
_EXIT = "\n$fbok = $?; if (-not $fbok) { if ($LASTEXITCODE) { $host.SetShouldExit($LASTEXITCODE) } else { $host.SetShouldExit(1) } }"


def _argv(command: str) -> list[str]:
    if IS_WIN:
        exe = shutil.which("pwsh") or "powershell.exe"
        prefix = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $ProgressPreference='SilentlyContinue'; "
        return [exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", prefix + command + _EXIT]
    return [shutil.which("bash") or "/bin/sh", "-lc", command]


def _kill(proc):
    try:
        if IS_WIN:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
        else:
            proc.kill()
    except Exception:
        pass


SHELL_DESC = ("Run a shell command in the workspace ({shell}). Returns exit code, stdout and stderr. "
              "Use background=true for servers/watchers (then use process_output / process_kill). "
              "Avoid interactive commands. Environment variables that hold keys or tokens are not passed on.")


@tool("run_command", SHELL_DESC.format(shell="PowerShell" if IS_WIN else "bash"),
      {"properties": {"command": {"type": "string"},
                      "timeout": {"type": "integer", "description": "seconds, default 120, max 900"},
                      "cwd": {"type": "string", "description": "working dir (default: workspace)"},
                      "background": {"type": "boolean"}}, "required": ["command"]}, risk="exec")
async def run_command(ctx: ToolContext, command: str, timeout: int = 120, cwd: str = "", background: bool = False):
    wd = ctx.resolve(cwd) if cwd else ctx.workspace
    env = guard.command_env(config.load())
    if background and store.is_private(ctx.session_id):  # incognito: the output stays in memory
        pid = uuid.uuid4().hex[:6]
        proc = await asyncio.create_subprocess_exec(*_argv(command), cwd=str(wd), env=env, stdout=asyncio.subprocess.PIPE,
                                                    stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        buf = bytearray()
        PROCS[pid] = {"proc": proc, "log": buf, "command": command, "started": time.time(), "session": ctx.session_id,
                      "reader": asyncio.create_task(_collect(proc.stdout, buf))}
        await asyncio.sleep(1.5)
        return f"Started background process id={pid} (os pid {proc.pid}). First output:\n{_tail(buf, 2000)}"
    if background:
        pid = uuid.uuid4().hex[:6]
        log = LOGS_DIR / f"proc_{pid}.log"
        fh = open(log, "wb")
        proc = await asyncio.create_subprocess_exec(*_argv(command), cwd=str(wd), env=env, stdout=fh, stderr=subprocess.STDOUT,
                                                    stdin=subprocess.DEVNULL)
        PROCS[pid] = {"proc": proc, "log": log, "fh": fh, "command": command, "started": time.time(),
                      "session": ctx.session_id}
        await asyncio.sleep(1.5)
        return f"Started background process id={pid} (os pid {proc.pid}). First output:\n{_tail(log, 2000)}"
    timeout = max(1, min(int(timeout or 120), 900))
    proc = await asyncio.create_subprocess_exec(*_argv(command), cwd=str(wd), env=env, stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.PIPE, stdin=subprocess.DEVNULL)
    stop = ctx.extra.get("stop_event")
    try:
        comm = asyncio.ensure_future(proc.communicate())
        waiters = [comm]
        if stop is not None:
            waiters.append(asyncio.ensure_future(stop.wait()))
        done, _ = await asyncio.wait(waiters, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
        for w in waiters[1:]:
            w.cancel()
        if comm not in done:
            _kill(proc)
            comm.cancel()
            reason = "stopped by user" if stop is not None and stop.is_set() else f"timed out after {timeout}s"
            raise ToolError(f"Command {reason}. Consider background=true for long-running processes.")
        out, err = comm.result()
    except asyncio.CancelledError:
        _kill(proc)
        raise
    o = out.decode("utf-8", "replace").rstrip()
    e = err.decode("utf-8", "replace").rstrip()
    res = f"exit code: {proc.returncode}"
    if o:
        res += f"\n--- stdout ---\n{o}"
    if e:
        res += f"\n--- stderr ---\n{e}"
    return res


async def _collect(stream, buf: bytearray, most: int = 2_000_000):
    while data := await stream.read(65536):
        buf += data
        del buf[:-most]


def _drop_log(p: dict):
    p["fh"].close()
    for _ in range(20):  # the program that wrote it may take a moment to end
        try:
            return p["log"].unlink(missing_ok=True)
        except OSError:
            time.sleep(0.05)


def forget(sid: str):
    """End the background commands of a session and drop their output."""
    for pid in [k for k, v in PROCS.items() if v["session"] == sid]:
        p = PROCS.pop(pid)
        if p["proc"].returncode is None:
            _kill(p["proc"])
        if isinstance(p["log"], bytearray):
            p["log"].clear()
        else:
            _drop_log(p)


def _mine(ctx: ToolContext) -> dict[str, dict]:
    """The background commands a session may see: not those of somebody's incognito conversation."""
    return {k: v for k, v in PROCS.items() if v["session"] == ctx.session_id or not store.is_private(v["session"])}


def _tail(log, n):
    if isinstance(log, bytearray):
        return bytes(log[-n:]).decode("utf-8", "replace")
    try:
        data = log.read_bytes()
        return data[-n:].decode("utf-8", "replace")
    except OSError:
        return ""


@tool("process_output", "Show status and recent output of background processes (omit id to list all).",
      {"properties": {"id": {"type": "string"}, "chars": {"type": "integer"}}}, risk="read")
async def process_output(ctx: ToolContext, id: str = "", chars: int = 4000):
    if not id:
        if not _mine(ctx):
            return "No background processes."
        return "\n".join(f"{k}: {'running' if v['proc'].returncode is None else 'exit ' + str(v['proc'].returncode)}"
                         f"  {v['command'][:80]}" for k, v in _mine(ctx).items())
    p = _mine(ctx).get(id)
    if not p:
        raise ToolError(f"No process {id}")
    st = "running" if p["proc"].returncode is None else f"exited {p['proc'].returncode}"
    return f"[{st}]\n{_tail(p['log'], int(chars or 4000))}"


@tool("process_kill", "Kill a background process started with run_command(background=true).",
      {"properties": {"id": {"type": "string"}}, "required": ["id"]}, risk="exec")
async def process_kill(ctx: ToolContext, id: str):
    p = _mine(ctx).get(id)
    if not p:
        raise ToolError(f"No process {id}")
    PROCS.pop(id)
    _kill(p["proc"])
    if "fh" in p:
        _drop_log(p)
    return f"Killed {id}"
