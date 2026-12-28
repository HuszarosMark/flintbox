"""A stand-in for a rented GPU machine: a folder on this computer in which the real helper (machine_agent.py) runs. What is
not real: the SSH connection (tests/test_machine_ssh.py has a real one), the GPU, and the provider - `runpodctl` only
writes down that it was called."""
from __future__ import annotations

import asyncio
import json
import os
import shlex
import sys
import time
from pathlib import Path

from flintbox import machines

KEYS = ["ssh-ed25519 " + "A" * 68]
SMI = "import sys\nprint('NVIDIA H200, 143771, 4')\n"
CTL = "import sys, pathlib\nopen(pathlib.Path(__file__).with_name('stopped.txt'), 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
WRITE = ("import sys, os, json; r = sys.argv[1]; os.makedirs(r, exist_ok=True); open(os.path.join(r, 'agent.py'), 'wb')"
         ".write(sys.stdin.buffer.read()); print('Welcome!\\nFLINTBOX:' + json.dumps({'root': r, 'python': sys.executable}))")


class FakeMachine:
    """broken: how many of the next connections fail; cut: the next transfer ends after so many bytes."""

    def __init__(self, folder: Path, provider: str = "runpod"):
        self.root, self.bin = folder / "work", folder / "bin"
        self.bin.mkdir(parents=True)
        self.broken, self.cut, self.calls, self.tunnels = 0, 0, [], 0
        for name, code in (("nvidia-smi", SMI), ("runpodctl", CTL)):
            (self.bin / f"{name}.py").write_text(code, encoding="utf-8")
            if sys.platform == "win32":
                (self.bin / f"{name}.cmd").write_text(f'@"{sys.executable}" "{self.bin / (name + ".py")}" %*\n', encoding="utf-8")
            else:
                f = self.bin / name
                f.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{self.bin / (name + ".py")}" "$@"\n', encoding="utf-8")
                f.chmod(0o755)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("RUNPOD", "CONTAINER", "HF_"))}
        self.env = {**env, "PATH": f"{self.bin}{os.pathsep}{env.get('PATH', '')}", "FLINTBOX_AGENT_TICK": "0.1", "HOME": str(folder)}
        if provider == "runpod":
            self.env["RUNPOD_POD_ID"] = "pod123"

    def stops(self) -> list[str]:
        f = self.bin / "stopped.txt"
        return f.read_text(encoding="utf-8").splitlines() if f.exists() else []

    def end(self):
        """Nothing of the machine outlives the test: without a lease the watchdog ends, and commands end when asked."""
        until = time.monotonic() + 15
        while True:
            try:
                (self.root / "lease.json").unlink(missing_ok=True)
                break
            except PermissionError:  # Windows: the watchdog is reading it just now
                assert time.monotonic() < until, "lease.json stays in use"
                time.sleep(0.02)
        for d in (self.root / "jobs").glob("*"):
            (d / "stop").touch()
        while time.monotonic() < until and ((self.root / "watch.alive").exists() or any(
                '"state": "running"' in f.read_text(encoding="utf-8") for f in (self.root / "jobs").glob("*/state.json"))):
            time.sleep(0.05)
        assert time.monotonic() < until, "a process of the fake machine is still running"

    def transport(self):
        fake = self

        class Local:
            def __init__(self, m):
                self.m = m

            async def _exec(self, argv):
                kw = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
                return await asyncio.create_subprocess_exec(*argv, stdin=-1, stdout=-1, stderr=-1, env=fake.env, limit=1 << 22, **kw)

            async def spawn(self, command):
                if fake.broken:
                    fake.broken -= 1
                    return await self._exec([sys.executable, "-c", "import sys; print('Connection reset by peer', file=sys.stderr); sys.exit(255)"])
                if command.startswith("sh -c"):
                    return await self._exec([sys.executable, "-c", WRITE, str(fake.root)])
                argv = shlex.split(command)
                fake.calls.append((argv[2], json.loads(argv[3])))
                if fake.cut and argv[2] in ("send", "recv"):
                    n, fake.cut = fake.cut, 0
                    return _Cut(await self._exec(argv), n)
                return await self._exec(argv)

            async def tunnel(self, local, remote):
                fake.tunnels += 1
                return await self._exec([sys.executable, "-c", FORWARD, str(local), str(remote)])
        return Local


FORWARD = """
import socket, sys, threading
def pump(a, b):
    try:
        while (d := a.recv(65536)): b.sendall(d)
    except OSError: pass
    for s in (a, b):
        try: s.shutdown(socket.SHUT_RDWR)
        except OSError: pass
srv = socket.create_server(("127.0.0.1", int(sys.argv[1])))
while True:
    c, _ = srv.accept()
    try: r = socket.create_connection(("127.0.0.1", int(sys.argv[2])))
    except OSError: c.close(); continue
    threading.Thread(target=pump, args=(c, r), daemon=True).start()
    threading.Thread(target=pump, args=(r, c), daemon=True).start()
"""


class _Cut:
    """A process whose stream breaks after n bytes, as when the network goes."""

    def __init__(self, p, n):
        self.p, self.left, self.stdin, self.stdout, self.stderr = p, n, self, self, p.stderr

    returncode = property(lambda self: self.p.returncode)

    def kill(self):
        self.p.kill()

    def write(self, b):
        if self.left <= 0:
            raise ConnectionResetError
        self.p.stdin.write(b[:self.left])
        self.left -= len(b)

    async def drain(self):
        await self.p.stdin.drain()

    def close(self):
        self.p.stdin.close()

    async def readuntil(self, m):
        return await self.p.stdout.readuntil(m)

    async def read(self, n=-1):
        if n < 0:
            return await self.p.stdout.read()
        b = await self.p.stdout.read(min(n, max(0, self.left)))
        self.left -= len(b)
        return b


def add(**kw) -> dict:
    """A machine in the list, already confirmed."""
    return machines.save({"name": "Pod", "platform": "runpod", "host": "203.0.113.7", "port": 22022, "host_keys": KEYS, **kw})


async def until(cond, why: str, seconds: float = 40):
    end = time.monotonic() + seconds
    while not (v := cond()):
        assert time.monotonic() < end, why
        await asyncio.sleep(0.05)
    return v
