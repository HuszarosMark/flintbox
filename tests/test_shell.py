"""run_command: what the agent gets back from a command."""
import asyncio
import os
import subprocess
import time

import pytest

from flintbox.tools import ToolError, shell

WIN = pytest.mark.skipif(os.name != "nt", reason="PowerShell")


@WIN
def test_a_command_that_starts_a_program_is_over_when_it_is_over(ctx, workspace, run):
    """Start-Process -NoNewWindow gives the started program the same output. The command once waited for its end until the time
    limit, and what it had printed was lost."""
    t = time.monotonic()
    try:
        out = run(shell.run_command(ctx, "'the build is ready'; $p = Start-Process -NoNewWindow -PassThru ping -ArgumentList '-n','15','127.0.0.1'; "
                                         "$p.Id | Set-Content pid.txt", timeout=12))
        assert out.startswith("exit code: 0") and "the build is ready" in out and "goes on running" in out
        assert time.monotonic() - t < 10
        pid = (workspace / "pid.txt").read_text().strip()
        assert pid in subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True).stdout  # it is not ended
    finally:
        subprocess.run(["taskkill", "/F", "/PID", (workspace / "pid.txt").read_text().strip()], capture_output=True)


@WIN
def test_a_time_out_tells_what_was_printed(ctx, run):
    t = time.monotonic()
    with pytest.raises(ToolError) as e:
        run(shell.run_command(ctx, "'step one done'; [Console]::Error.WriteLine('a warning'); Start-Sleep 30", timeout=5))
    assert "timed out after 5s" in str(e.value) and "step one done" in str(e.value) and "a warning" in str(e.value) and time.monotonic() - t < 15


@WIN
def test_both_outputs_and_the_exit_code_are_complete(ctx, run):
    out = run(shell.run_command(ctx, "1..30000 | % { \"line $_ árvíz\" }; [Console]::Error.WriteLine('oops'); cmd /c exit 3"))
    assert out.startswith("exit code: 3\n--- stdout ---\nline 1 árvíz") and "line 30000 árvíz" in out and out.count("line ") == 30000
    assert out.endswith("--- stderr ---\noops")
    assert run(shell.run_command(ctx, "$null")) == "exit code: 0"


@WIN
def test_stop_ends_the_command_at_once(ctx, run):
    async def go():
        ctx.extra["stop_event"] = stop = asyncio.Event()
        asyncio.get_running_loop().call_later(2, stop.set)
        t = time.monotonic()
        with pytest.raises(ToolError, match="stopped by user"):
            await shell.run_command(ctx, "Start-Sleep 60")
        assert time.monotonic() - t < 8
    run(go())
