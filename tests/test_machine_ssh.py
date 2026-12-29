"""The connection to a rented machine over real SSH: this computer's own OpenSSH client against an SSH server that listens on
127.0.0.1 for the time of a test (asyncssh, a development dependency)."""
from __future__ import annotations

import asyncio
import hashlib
import os
import shutil
import socket
import sys
from pathlib import Path

import pytest

asyncssh = pytest.importorskip("asyncssh")

from flintbox import machines  # noqa: E402


def _shell() -> str | None:
    if sys.platform != "win32":
        return shutil.which("sh")
    git = shutil.which("git")  # not System32's bash.exe: that one is WSL
    for up in Path(git).parents if git else []:
        if (up / "usr" / "bin" / "sh.exe").exists():
            return str(up / "usr" / "bin" / "sh.exe")
    return None


SH = _shell()
pytestmark = pytest.mark.skipif(not SH, reason="no POSIX shell for the server's side")


class Server:
    def __init__(self, folder: Path):
        self.folder, self.key, self.live, self.auth = folder, asyncssh.generate_private_key("ssh-ed25519"), [], folder / "authorized"
        (folder / "bin").mkdir(parents=True)
        py = folder / "bin" / "python3"
        py.write_text(f'#!/bin/sh\nexec "{Path(sys.executable).as_posix()}" "$@"\n', encoding="utf-8", newline="\n")
        py.chmod(0o755)
        self.auth.write_text(machines.public_key() + "\n", encoding="utf-8")

    async def __aenter__(self):
        outer = self

        class Connection(asyncssh.SSHServer):
            def connection_made(self, conn):
                outer.live.append(conn)

            def connection_requested(self, host, port, *_):
                return host == "127.0.0.1"

        async def handle(p):
            path = f"{self.folder / 'bin'}{os.pathsep}{Path(SH).parent}{os.pathsep}{os.environ['PATH']}"
            sub = await asyncio.create_subprocess_exec(SH, "-c", p.command, stdin=-1, stdout=-1, stderr=-1, env={
                **os.environ, "PATH": path, "HOME": self.folder.as_posix(), "MSYS2_ARG_CONV_EXCL": "{"})
            await p.redirect(sub.stdin, sub.stdout, sub.stderr)
            p.exit(await sub.wait())
        self.srv = await asyncssh.listen("127.0.0.1", 0, server_host_keys=[self.key], server_factory=Connection,
                                         authorized_client_keys=str(self.auth), process_factory=handle, encoding=None)
        self.port = self.srv.get_port()
        return self

    async def __aexit__(self, *_):
        self.srv.close()
        for c in self.live:
            c.abort()

    async def add(self) -> dict:
        m = {"host": "127.0.0.1", "port": self.port, "user": "root", "name": "ssh test"}
        seen = await asyncio.to_thread(machines.scan, m)
        assert seen["fingerprints"] == ["ssh-ed25519 " + self.key.get_fingerprint()]
        return machines.save({**m, "host_keys": seen["host_keys"]})


@pytest.fixture(autouse=True)
def clean():
    machines.LIST.unlink(missing_ok=True)
    yield
    machines.LIST.unlink(missing_ok=True)


def test_commands_and_files_over_real_ssh(run, tmp_path):
    async def go():
        async with Server(tmp_path / "srv") as srv:
            link = machines.Link(await srv.add())
            info = await link.call("info", {"platform": "other"})
            assert info["python"] == sys.version.split()[0] and link.root.endswith("/flintbox-work")
            data = os.urandom(2_500_000)  # every byte value: nothing on the way may change line ends
            (tmp_path / "w.safetensors").write_bytes(data)
            await link.put(tmp_path / "w.safetensors", "runs/a/out/w.safetensors")
            assert await link.fetch("runs/a/out", tmp_path / "home") == []
            assert hashlib.sha256((tmp_path / "home/w.safetensors").read_bytes()).digest() == hashlib.sha256(data).digest()
    run(go())


def test_another_identity_is_refused(run, tmp_path):
    async def go():
        async with Server(tmp_path / "a") as real, Server(tmp_path / "b") as other:
            m = await real.add()
            fake = machines.save({**m, "port": other.port, "host_keys": m["host_keys"]})  # somebody else answers at the address
            with pytest.raises(machines.Refused, match="another identity"):
                await machines.Link(fake).call("info", {})
            assert not (tmp_path / "b" / "flintbox-work").exists()  # nothing was sent there
    run(go())


def test_a_key_the_machine_does_not_know_is_explained(run, tmp_path):
    async def go():
        async with Server(tmp_path / "srv") as srv:
            m = await srv.add()
            srv.auth.write_text(asyncssh.generate_private_key("ssh-ed25519").export_public_key().decode(), encoding="utf-8")
            srv.srv.close()
            async with Server(tmp_path / "again") as two:
                two.srv.close()
            other = await asyncssh.listen("127.0.0.1", 0, server_host_keys=[srv.key], authorized_client_keys=str(srv.auth))
            m = machines.save({**m, "port": other.get_port(), "host_keys": m["host_keys"]})
            with pytest.raises(machines.Refused, match="does not accept Flintbox's key"):
                await asyncio.wait_for(machines.Link(m).call("info", {}), 30)
            other.close()
    run(go())


def test_the_tunnel_comes_back(run, tmp_path):
    async def go():
        async def echo(r, w):
            w.write(b"hello")
            await w.drain()
            w.close()

        async def ask(port):
            for _ in range(100):
                try:
                    r, w = await asyncio.open_connection("127.0.0.1", port)
                    b = await asyncio.wait_for(r.read(5), 5)
                    w.close()
                    if b == b"hello":
                        return True
                except OSError:
                    pass
                await asyncio.sleep(0.2)
            return False
        target = await asyncio.start_server(echo, "127.0.0.1", 0)
        async with Server(tmp_path / "srv") as srv:
            link = machines.Link(await srv.add())
            async with machines.Tunnel(link, target.sockets[0].getsockname()[1]) as t:
                assert await ask(t.port)
                with socket.socket() as s, pytest.raises(OSError):  # only this computer can use it
                    s.settimeout(2)
                    s.connect((socket.gethostbyname(socket.gethostname()), t.port))
                for c in srv.live:
                    c.abort()
                assert await ask(t.port)
        target.close()
    run(go())


def test_the_identity_is_read_when_keyscan_cannot(run, tmp_path, monkeypatch):
    """Windows' ssh-keyscan cannot talk to new SSH servers. Then the ssh client asks: the same identity, and no login."""
    real = machines._tool
    monkeypatch.setattr(machines, "_tool", lambda n: sys.executable if n == "ssh-keyscan" else real(n))  # ends without an answer

    async def go():
        async with Server(tmp_path / "srv") as srv:
            m = await srv.add()
            assert (await machines.Link(m).call("info", {"platform": "other"}))["python"] == sys.version.split()[0]
            port = srv.port
        with pytest.raises(RuntimeError, match="No SSH server answers"):
            await asyncio.to_thread(machines.scan, {"host": "127.0.0.1", "port": port, "user": "root"})
    run(go())
