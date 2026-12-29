"""Rented GPU machines: the list, the rules of the connection, transfers that break, and the helper that watches the
money on the machine (flintbox/machines.py, flintbox/machine_agent.py)."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time

import pytest
from fake_machine import KEYS, FakeMachine, add, until

from flintbox import machine_agent, machines, policy, share


@pytest.fixture(autouse=True)
def clean():
    machines.LIST.unlink(missing_ok=True)
    yield
    machines.LIST.unlink(missing_ok=True)


@pytest.fixture
def pod(tmp_path, monkeypatch):
    f = FakeMachine(tmp_path / "pod")
    monkeypatch.setattr(machines, "TRANSPORT", f.transport())
    real = asyncio.sleep
    monkeypatch.setattr(machines.asyncio, "sleep", lambda s: real(min(s, 0.05)))  # no waiting between two tries
    yield f
    f.end()


# ------------------------------------------------------------------ the list
@pytest.mark.parametrize("text, want", [
    ("ssh root@194.68.245.10 -p 22014 -i ~/.ssh/id_ed25519", {"user": "root", "host": "194.68.245.10", "port": "22014"}),
    ("ssh -p 41234 root@ssh5.vast.ai -L 8080:localhost:8080", {"user": "root", "host": "ssh5.vast.ai", "port": "41234"}),
    ("ssh ubuntu@129.146.1.2", {"user": "ubuntu", "host": "129.146.1.2"}),
    ("root@1.2.3.4:2222", {"user": "root", "host": "1.2.3.4", "port": "2222"}),
])
def test_the_command_a_provider_shows_is_understood(text, want):
    assert machines.parse_command(text) == want


@pytest.mark.parametrize("bad", [
    {"host": "-oProxyCommand=calc"}, {"host": "a b"}, {"host": "x;reboot"}, {"host": ""}, {"host": "$(id)"},
    {"host": "h", "user": "-oProxyCommand=calc"}, {"host": "h", "user": "a b"}, {"host": "h", "port": 0}, {"host": "h", "port": "x"},
    {"host": "h", "workdir": "relative"}, {"host": "h", "workdir": "/a/../etc"}, {"host": "h", "workdir": "/a;b"}, {"host": "h", "workdir": "/"},
    {"host": "h", "max_hours": 0}, {"host": "h", "max_hours": -1}, {"host": "h", "max_hours": "nan"}, {"host": "ssh.runpod.io"},
])
def test_what_could_change_the_ssh_command_is_refused(bad):
    with pytest.raises(RuntimeError):
        machines.save(bad)


def test_there_is_always_a_time_limit_and_the_machine_stops_by_default():
    m = machines.save({"host": "h"})
    assert m["max_hours"] == 8 and m["idle_minutes"] == 15 and m["stop"] and not m["hf_token"]


def test_a_new_address_must_be_confirmed_again():
    m = add()
    assert m["host_keys"] == KEYS
    assert machines.save({**m, "host_keys": None, "price_hour": 3.5})["host_keys"] == KEYS
    moved = machines.save({**m, "host_keys": None, "port": 23000})
    assert not moved["host_keys"]
    with pytest.raises(machines.Refused, match="confirm its identity"):
        machines.SSH(moved)


def test_the_policy_can_forbid_rented_machines(monkeypatch):
    for p, ok in (({}, True), ({"rented_machines": False}, False), ({"allowed_providers": ["https://llm.acme.example"]}, False),
                  ({"allowed_providers": [], "rented_machines": True}, True), ({"_error": "unreadable"}, False)):
        monkeypatch.setattr(policy, "get", lambda p=p: p)
        assert policy.machines_allowed() is ok, p
    with pytest.raises(RuntimeError, match="organization"):
        machines.save({"host": "h"})


def test_a_tunnel_does_not_make_a_model_local():
    assert share.is_local({"base_url": "http://127.0.0.1:5000/v1"})
    assert not share.is_local({"base_url": "http://127.0.0.1:5000/v1", "remote": True})


# ------------------------------------------------------------------ the connection
def test_the_ssh_command_is_strict():
    a = machines.SSH(add()).argv()
    opts = {a[i + 1] for i, x in enumerate(a) if x == "-o"}
    assert {"StrictHostKeyChecking=yes", "BatchMode=yes", "PasswordAuthentication=no", "ForwardAgent=no", "IdentitiesOnly=yes",
            "ClearAllForwardings=yes", "UpdateHostKeys=no", "ServerAliveInterval=15"} <= opts
    assert a[a.index("-F") + 1] == "none"  # nothing of the user's own SSH configuration
    f = machines.SSH(add()).argv("127.0.0.1:5:127.0.0.1:6")
    assert "ExitOnForwardFailure=yes" in f and f[f.index("-L") + 1] == "127.0.0.1:5:127.0.0.1:6"


@pytest.mark.parametrize("err, kind, text", [
    ("@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED! @", machines.Refused, "another identity"),
    ("Host key verification failed.", machines.Refused, "another identity"),
    ("root@1.2.3.4: Permission denied (publickey).", machines.Refused, "does not accept"),
    ("ssh: connect to host 1.2.3.4 port 22: Connection timed out", machines.Unreachable, "timed out"),
    ("client_loop: send disconnect: Connection reset", machines.Unreachable, "reset"),
])
def test_only_a_lost_connection_is_worth_another_try(err, kind, text):
    e = machines._explain(err)
    assert type(e) is kind and text in str(e)


def test_a_broken_connection_is_tried_again(run, pod):
    async def go():
        said = []
        link = machines.Link(add(), said.append)
        pod.broken = 3
        await link.steady(link.install)
        info = await link.call("info", {"platform": "runpod"})
        assert info["gpus"] == [{"name": "NVIDIA H200", "vram_gb": 140.4, "used_gb": 0.0}] and info["stop_method"] == "runpod"
        assert "trying again" in said[0] and said[-1] == "connected again"
        pod.broken = 99
        with pytest.raises(machines.Unreachable):
            await link.steady(lambda: link.call("info"), patience=0.2)
    run(go())


def test_transfers_go_on_where_they_broke_and_are_checked(run, pod, tmp_path):
    async def go():
        data = os.urandom(3_000_000)
        src, back = tmp_path / "a b.safetensors", tmp_path / "home" / "x.safetensors"
        src.write_bytes(data)
        sha = hashlib.sha256(data).hexdigest()
        link = machines.Link(add())
        await link.install()
        pod.cut = 1_500_000
        await link.put(src, "runs/r1/x.safetensors")
        assert (pod.root / "runs/r1/x.safetensors").read_bytes() == data
        at = [a["at"] for c, a in pod.calls if c == "recv"]
        assert len(at) == 2 and at[0] == 0 and at[1] > 0  # the second try did not start over
        pod.cut = 1_000_000
        await link.get("runs/r1/x.safetensors", back, len(data), sha)
        assert back.read_bytes() == data
        assert [a["at"] for c, a in pod.calls if c == "send"] == [0, 1_000_000]
        n = len(pod.calls)
        await link.put(src, "runs/r1/x.safetensors")  # there already: not sent again
        assert [c for c, _ in pod.calls[n:]] == ["have"]
        with pytest.raises(RuntimeError, match="damaged"):
            await link.get("runs/r1/x.safetensors", tmp_path / "y.safetensors", len(data), "0" * 64)
        assert not (tmp_path / "y.safetensors").exists()
    run(go())


@pytest.mark.parametrize("name, ok", [
    ("adapter/adapter_model.safetensors", True), ("merged/model-00001-of-00002.safetensors", True), ("tokenizer.json", True),
    ("../../evil.json", False), ("/etc/x.json", False), ("a/..%2f/x.json", False), ("C:/x.json", False), ("a\\..\\b.json", False),
    ("pytorch_model.bin", False), ("modeling_x.py", False), ("run.exe", False), ("x.pt", False), ("nul.json", False), (".hidden.json", False),
])
def test_only_harmless_files_come_home(name, ok):
    assert machines.safe_name(name) is ok


def test_a_machine_cannot_write_outside_of_the_folder(run, pod, tmp_path, monkeypatch):
    async def go():
        link = machines.Link(add())

        async def call(cmd, args=None, **_):
            return {"files": [{"path": "../../evil.json", "size": 1, "sha256": "0"}, {"path": "code.py", "size": 1, "sha256": "0"}]}
        monkeypatch.setattr(link, "call", call)
        assert await link.fetch("runs/x/out", tmp_path / "in" / "here") == ["../../evil.json", "code.py"]
        assert not (tmp_path / "evil.json").exists()
    run(go())


# ------------------------------------------------------------------ the helper on the machine
def test_the_helper_stays_in_its_folder():
    for p in ("..", "../x", "/etc/passwd", "a/../../b"):
        with pytest.raises(ValueError):
            machine_agent.inside(p)
    for n in ("../x", "a/b", "", "a b"):
        with pytest.raises(ValueError):
            machine_agent.job_dir(n)


def test_when_a_machine_stops():
    now = 100_000.0
    ls = {"stop": True, "idle": 900, "deadline": now + 100}
    halt = machine_agent.should_halt
    assert not halt(ls, False, 800, now)
    assert halt(ls, False, 901, now)  # nothing runs, Flintbox is silent
    assert not halt(ls, True, 90_000, now)  # a training goes on without Flintbox ...
    assert not halt({**ls, "deadline": now - 60}, True, 0, now)  # ... may still save its checkpoint ...
    assert halt({**ls, "deadline": now - machine_agent.HARD_S - 1}, True, 0, now)  # ... but not for ever
    assert not halt({**ls, "stop": False}, False, 90_000, now)
    why = machine_agent.why_stop
    assert why({}, {"deadline": now - 1}, False, now) == "limit" and why({}, ls, True, now) == "stopped"
    assert why({"service": True}, {**ls, "beat": now - 901}, False, now) == "unused"
    assert why({}, {**ls, "beat": now - 901}, False, now) == ""


def test_a_provider_that_goes_on_billing_is_not_said_to_stop(monkeypatch):
    monkeypatch.setattr(machine_agent, "machine_env", lambda: {"RUNPOD_POD_ID": "x", "RUNPOD_API_KEY": "k"})
    assert machine_agent.stop_method("runpod") == "runpod" and machine_agent.stop_method("lambda") == ""
    assert not machine_agent.halt("lambda")
    monkeypatch.setattr(machine_agent, "machine_env", dict)
    assert machine_agent.stop_method("runpod") == "" and machine_agent.stop_method("vast") == ""


def _start(link, name, code, **kw):
    import sys
    return link.call("start", {"name": name, "argv": [sys.executable, "-c", code], **kw}, json.dumps({"SECRET": "s3cret"}).encode())


def test_work_goes_on_without_the_connection_and_secrets_do_not_stay(run, pod):
    async def go():
        link = machines.Link(add())
        await link.begin("me", "a test", 3600)
        code = "import os, time\nprint('got', os.environ['SECRET'][::-1], flush=True)\ntime.sleep(1)\nprint('end')"
        assert (await _start(link, "j1", code))["new"]
        assert not (await _start(link, "j1", code))["new"]  # the answer was lost, asked again: not started twice
        log, at = b"", 0
        import base64
        while True:
            st = await link.call("status", {"name": "j1", "owner": "me", "log_at": at})
            log, at = log + base64.b64decode(st["log"]), st["log_at"]
            if st["state"] != "running":
                break
        assert st["state"] == "done" and log.replace(b"\r", b"") == b"got terc3s\nend\n"
        assert not (pod.root / "jobs/j1/env.json").exists()
        assert b"s3cret" not in b"".join(p.read_bytes() for p in pod.root.rglob("*") if p.is_file())
        assert all("s3cret" not in json.dumps(a) for _, a in pod.calls)
    run(go())


def test_two_programs_do_not_use_one_machine_at_once(run, pod):
    async def go():
        link = machines.Link(add())
        await link.begin("one", "training a", 3600)
        with pytest.raises(RuntimeError, match="busy: training a"):
            await link.begin("two", "Data Prep", 3600)
        await link.begin("one", "training a", 0)  # the same work after a restart of Flintbox
        await link.release("one", now=False)
        await link.begin("two", "Data Prep", 3600)
        assert not pod.stops()
    run(go())


def test_the_time_limit_of_running_work_cannot_be_given_up(run, pod):
    async def go():
        link = machines.Link(add())
        await link.begin("me", "a test", 3600)
        await _start(link, "work", "import time\ntime.sleep(3)")
        assert (await link.release("me", now=True))["running"] and not pod.stops()
        assert json.loads((pod.root / "lease.json").read_text())["deadline"]
    run(go())


def test_the_time_limit_ends_the_work_on_the_machine_itself(run, pod):
    async def go():
        link = machines.Link(add())
        await link.begin("me", "a test", 1.5)
        await _start(link, "long", "import time\ntime.sleep(300)", grace=0.5)
        sf = pod.root / "jobs/long/state.json"  # nobody asks any more: only the machine watches
        await until(lambda: json.loads(sf.read_text())["state"] == "limit", "the limit was not kept")
        assert (pod.root / "jobs/long/finish").exists()  # it was asked to save first
    run(go())


def test_a_machine_whose_flintbox_crashed_stops_by_itself(run, pod):
    async def go():
        m = add()
        m["idle_minutes"] = 0.03  # 2 seconds instead of at least 5 minutes
        link = machines.Link(m)
        await link.begin("me", "a test", 3600)
        t0 = time.monotonic()
        await _start(link, "work", "import time\ntime.sleep(4)")
        await until(pod.stops, "it was not stopped")
        assert time.monotonic() - t0 > 4  # not while the work went on
        assert pod.stops()[0] == "pod stop pod123"
    run(go())


def test_nothing_ends_the_watchdog_before_the_machine_stops(monkeypatch, tmp_path):
    """Files that cannot be read, a full disk, a stop request that fails: it goes on until the machine is gone."""
    ls = {"stop": True, "platform": "runpod", "idle": 0, "beat": 0, "deadline": 0, "owner": ""}
    (tmp_path / "lease.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(machine_agent, "ROOT", str(tmp_path))
    monkeypatch.setattr(machine_agent, "TICK", 0.001)
    turns, halts = iter([ls, ValueError("x"), {"beat": 0}, OSError("disk full"), ls, ls, ls, ls]), []

    def lease():
        v = next(turns, None)
        if v is None:
            (tmp_path / "lease.json").unlink()  # the machine is gone
            return ls
        if isinstance(v, Exception):
            raise v
        return v

    def halt(platform):
        halts.append(platform)
        if len(halts) < 3:
            raise OSError("no network")
        return True
    monkeypatch.setattr(machine_agent, "lease", lease)
    monkeypatch.setattr(machine_agent, "halt", halt)
    monkeypatch.setattr(machine_agent, "running_jobs", lambda **_: (_ for _ in ()).throw(OSError("disk")))
    real = time.sleep
    monkeypatch.setattr(machine_agent.time, "sleep", lambda s: real(0.07))
    assert machine_agent.cmd_watch({}) == {"ok": True}
    assert len(halts) >= 3 and set(halts) == {"runpod"}


def test_an_unused_language_model_ends_and_the_machine_stops(run, pod):
    async def go():
        m = add()
        m["idle_minutes"] = 0.03
        link = machines.Link(m)
        await link.begin("me", "Data Prep", 3600)
        await _start(link, "llm", "import time\ntime.sleep(300)", service=True)
        await until(pod.stops, "it was not stopped")
        assert json.loads((pod.root / "jobs/llm/state.json").read_text())["state"] == "unused"
    run(go())


def test_a_machine_that_shall_not_stop_is_left_alone(run, pod):
    async def go():
        m = add(stop=False)
        m["idle_minutes"] = 0.01
        link = machines.Link(m)
        await link.begin("me", "a test", 3600)
        assert not (await link.release("me", now=True))["halted"]
        await asyncio.to_thread(time.sleep, 1.5)
        assert not pod.stops() and not (pod.root / "watch.alive").exists()
    run(go())


def test_check_and_wipe(run, pod):
    async def go():
        m = add()
        r = await machines.check(m["id"])
        assert r["gpus"][0]["name"] == "NVIDIA H200" and machines.get(m["id"])["seen"]["stop_method"] == "runpod"
        (pod.root / "runs" / "x").mkdir(parents=True)
        await machines.wipe(m["id"])
        assert not (pod.root / "runs").exists() and (pod.root / "agent.py").exists()
        assert await machines.halt(m["id"]) and pod.stops() == ["pod stop pod123"]
    run(go())


def test_the_page_never_gets_keys_and_errors_are_explained():
    from fastapi.testclient import TestClient

    from flintbox import auth, server
    c = TestClient(server.app, headers={"Authorization": f"Bearer {auth.token()}"}, base_url="http://127.0.0.1:7880")
    m = add()
    r = c.get("/api/machines").json()
    assert r["machines"][0]["trusted"] and r["machines"][0]["host_keys"] is None and r["platforms"]["lambda"]["stops"] is False
    key = c.get("/api/machines/key").json()["key"]
    assert key.startswith("ssh-ed25519 ") and "PRIVATE" in machines.KEY.read_text(encoding="utf-8")
    assert c.post("/api/machines", json={"host": "-oProxyCommand=calc"}).status_code == 400
    assert c.post(f"/api/machines/{m['id']}/explode").status_code == 404
    assert c.post("/api/machines/none/check").status_code == 400
    assert c.delete(f"/api/machines/{m['id']}").json() == {"ok": True} and not machines.all_machines()


def test_environments_go_to_the_fast_disk(tmp_path, monkeypatch):
    """On a network volume the setup of an environment took more than an hour. It goes to the machine's own disk when that has
    room, is found there again, and is made anew when a stop has emptied that disk."""
    mounts = tmp_path / "mounts"
    work, home = tmp_path / "volume" / "flintbox", tmp_path / "home"
    work.mkdir(parents=True)
    home.mkdir()
    line = f"overlay / overlay rw 0 0\nmfs#x:9421 {(tmp_path / 'volume').as_posix()} fuse.mfs rw 0 0\n"
    mounts.write_text(line, encoding="utf-8")
    monkeypatch.setattr(machine_agent.os.path, "realpath", lambda p: str(p).replace("\\", "/"))
    assert machine_agent.network_disk(work.as_posix(), mounts) and not machine_agent.network_disk(home.as_posix(), mounts)
    assert not machine_agent.network_disk((tmp_path / "volume2").as_posix(), mounts) and not machine_agent.network_disk("/x", tmp_path / "none")
    monkeypatch.undo()

    monkeypatch.setattr(machine_agent, "ROOT", str(work))
    monkeypatch.setattr(machine_agent.os.path, "expanduser", lambda p: str(home))
    monkeypatch.setattr(machine_agent, "network_disk", lambda p, *_: str(p) == str(work))
    free = [100e9]
    monkeypatch.setattr(machine_agent.shutil, "disk_usage", lambda p: type("D", (), {"free": free[0]}))
    spec, tries = {"own": True, "packages": []}, []

    def venv(folder, system):
        tries.append(folder)
        py = type(tmp_path)(folder).joinpath(*(("Scripts", "python.exe") if machine_agent.WIN else ("bin", "python")))
        py.parent.mkdir(parents=True)
        py.write_text("")
        return True
    monkeypatch.setattr(machine_agent, "make_venv", venv)
    ready = lambda: machine_agent.cmd_env({"kind": "llm", "spec": spec})["ready"]  # noqa: E731
    machine_agent.cmd_setup({"kind": "llm", "spec": spec})
    free[0] = 5e9  # full now, because of the environment itself: it is still found
    assert ready() and tries[-1].startswith(str(home)) and not (work / "env-llm").exists()
    machine_agent.shutil.rmtree(home / ".flintbox-env")  # the machine was stopped and started
    assert not ready()
    machine_agent.cmd_setup({"kind": "llm", "spec": spec})  # no room on the own disk: the volume, slow but possible
    assert ready() and tries[-1].startswith(str(work))
    monkeypatch.setattr(machine_agent, "make_venv", lambda f, s: False)
    with pytest.raises(SystemExit):
        machine_agent.cmd_setup({"kind": "llm", "spec": spec})
    assert not ready()  # a setup that failed does not count as the one before it
    monkeypatch.setattr(machine_agent, "make_venv", venv)
    free[0] = 100e9
    machine_agent.cmd_setup({"kind": "llm", "spec": spec})
    monkeypatch.setattr(machine_agent, "running_jobs", lambda: 0)
    assert ready() and tries[-1].startswith(str(home))
    assert machine_agent.cmd_wipe({})["ok"] and not list(home.glob(".flintbox-env/*/*"))
