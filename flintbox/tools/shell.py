"""Shell execution (PowerShell on Windows, bash elsewhere) with background process management."""
from __future__ import annotations

import asyncio
import shutil
import subprocess
import time
import uuid

from . import ToolContext, ToolError, tool
from ..config import IS_WIN, LOGS_DIR

PROCS: dict[str, dict] = {}


def _argv(command: str) -> list[str]:
    if IS_WIN:
        exe = shutil.which("pwsh") or "powershell.exe"
        prefix = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $ProgressPreference='SilentlyContinue'; "
        return [exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", prefix + command]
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
              "Avoid interactive commands.")


@tool("run_command", SHELL_DESC.format(shell="PowerShell" if IS_WIN else "bash"),
      {"properties": {"command": {"type": "string"},
                      "timeout": {"type": "integer", "description": "seconds, default 120, max 900"},
                      "cwd": {"type": "string", "description": "working dir (default: workspace)"},
                      "background": {"type": "boolean"}}, "required": ["command"]}, risk="exec")
async def run_command(ctx: ToolContext, command: str, timeout: int = 120, cwd: str = "", background: bool = False):
    wd = ctx.resolve(cwd) if cwd else ctx.workspace
    if background:
        pid = uuid.uuid4().hex[:6]
        log = LOGS_DIR / f"proc_{pid}.log"
        fh = open(log, "wb")
        proc = await asyncio.create_subprocess_exec(*_argv(command), cwd=str(wd), stdout=fh, stderr=subprocess.STDOUT,
                                                    stdin=subprocess.DEVNULL)
        PROCS[pid] = {"proc": proc, "log": log, "fh": fh, "command": command, "started": time.time(),
                      "session": ctx.session_id}
        await asyncio.sleep(1.5)
        return f"Started background process id={pid} (os pid {proc.pid}). First output:\n{_tail(log, 2000)}"
    timeout = max(1, min(int(timeout or 120), 900))
    proc = await asyncio.create_subprocess_exec(*_argv(command), cwd=str(wd), stdout=asyncio.subprocess.PIPE,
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


def _tail(log, n):
    try:
        data = log.read_bytes()
        return data[-n:].decode("utf-8", "replace")
    except OSError:
        return ""


@tool("process_output", "Show status and recent output of background processes (omit id to list all).",
      {"properties": {"id": {"type": "string"}, "chars": {"type": "integer"}}}, risk="read")
async def process_output(ctx: ToolContext, id: str = "", chars: int = 4000):
    if not id:
        if not PROCS:
            return "No background processes."
        return "\n".join(f"{k}: {'running' if v['proc'].returncode is None else 'exit ' + str(v['proc'].returncode)}"
                         f"  {v['command'][:80]}" for k, v in PROCS.items())
    p = PROCS.get(id)
    if not p:
        raise ToolError(f"No process {id}")
    st = "running" if p["proc"].returncode is None else f"exited {p['proc'].returncode}"
    return f"[{st}]\n{_tail(p['log'], int(chars or 4000))}"


@tool("process_kill", "Kill a background process started with run_command(background=true).",
      {"properties": {"id": {"type": "string"}}, "required": ["id"]}, risk="exec")
async def process_kill(ctx: ToolContext, id: str):
    p = PROCS.pop(id, None)
    if not p:
        raise ToolError(f"No process {id}")
    _kill(p["proc"])
    p["fh"].close()
    return f"Killed {id}"
