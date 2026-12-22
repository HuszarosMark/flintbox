"""trainenv: where training runs – the Windows environment or one inside WSL 2 (commands, paths, variables)."""
import pytest

from flintbox import train, trainenv


@pytest.fixture
def wsl(monkeypatch):
    monkeypatch.setattr(trainenv, "settings", lambda cfg=None: {"backend": "wsl", "distro": "Ubuntu"})
    monkeypatch.setattr(trainenv, "_wsl_exe", lambda: "wsl.exe")
    monkeypatch.setattr(trainenv, "wsl_home", lambda d: "/home/me")


def test_windows_paths_become_mnt_paths():
    assert trainenv.to_wsl(r"C:\Users\me\data\x.json") == "/mnt/c/Users/me/data/x.json"
    assert trainenv.to_wsl("D:/models/q") == "/mnt/d/models/q"
    for s in ("Qwen/Qwen3-4B", "/home/me/x", "", "C:relative"):
        assert trainenv.to_wsl(s) == s


def test_a_whole_config_is_translated_only_for_wsl():
    cfg = {"base_model": "Qwen/Qwen3-4B", "output_dir": r"E:\runs\a", "files": [r"C:\a.txt", 3], "n": 2, "deep": {"p": r"C:\b"}}
    assert trainenv.to_backend(cfg, False) == cfg
    out = trainenv.to_backend(cfg, True)
    assert out == {"base_model": "Qwen/Qwen3-4B", "output_dir": "/mnt/e/runs/a", "files": ["/mnt/c/a.txt", 3], "n": 2,
                   "deep": {"p": "/mnt/c/b"}}


def test_windows_backend_uses_the_windows_python(monkeypatch):
    monkeypatch.setattr(trainenv, "settings", lambda cfg=None: {"backend": "windows", "distro": ""})
    assert trainenv.python_cmd(["x.py", r"C:\cfg.json"]) == [str(train.env_python()), "x.py", r"C:\cfg.json"]


def test_wsl_command_runs_the_linux_python_and_writes_a_pid(wsl):
    cmd = trainenv.python_cmd([r"C:\app\train_script.py", r"C:\jobs\1\config.json"], pidfile="/tmp/f-1.pid")
    assert cmd[:4] == ["wsl.exe", "-d", "Ubuntu", "--exec"]
    assert "echo $$ > /tmp/f-1.pid" in cmd[6]
    assert cmd[-3:] == ["/home/me/.flintbox/train-env/bin/python", "/mnt/c/app/train_script.py", "/mnt/c/jobs/1/config.json"]


def test_no_distribution_is_a_clear_error(monkeypatch):
    monkeypatch.setattr(trainenv, "settings", lambda cfg=None: {"backend": "wsl", "distro": ""})
    monkeypatch.setattr(trainenv, "distros", lambda: [])
    with pytest.raises(RuntimeError, match="no WSL distribution"):
        trainenv.python_cmd(["x.py"])


def test_variables_reach_linux_through_wslenv(wsl):
    env = trainenv.child_env({"HF_TOKEN": "t", "PYTHONUNBUFFERED": "1", "OTHER": "x", "WSLENV": "FOO/p"})
    parts = env["WSLENV"].split(":")
    assert parts[0] == "FOO/p" and "HF_TOKEN/u" in parts and "PYTHONUNBUFFERED/u" in parts and not any("OTHER" in p for p in parts)


def test_install_commands_stay_inside_the_linux_home(monkeypatch):
    monkeypatch.setattr(trainenv, "_wsl_exe", lambda: "wsl.exe")
    cmds = trainenv.install_cmds("cuda", "Ubuntu")
    text = "\n".join(c[-1] for c in cmds)
    assert all(c[:4] == ["wsl.exe", "-d", "Ubuntu", "--exec"] for c in cmds)
    assert "astral.sh/uv/install.sh" in cmds[0][-1] and "$HOME/.flintbox/train-env" in text
    assert "download.pytorch.org/whl/cu128" in text and "liger-kernel" in text and "bitsandbytes" in text
    assert "sudo" not in text


def test_wsl_unavailable(monkeypatch):
    monkeypatch.setattr(trainenv, "_wsl_exe", lambda: None)
    assert trainenv.wsl_status() == {"available": False, "distros": [], "distro": ""}
    assert trainenv.distros() == []


def test_wsl_lists_are_utf16():
    assert trainenv._decode("Ubuntu\r\n".encode("utf-16-le")).strip() == "Ubuntu"
    assert trainenv._decode(b"/home/me") == "/home/me"


def test_saving_the_backend(monkeypatch):
    saved = {}
    monkeypatch.setattr("flintbox.config.save", lambda cfg: saved.update(cfg))
    monkeypatch.setattr(trainenv, "distros", lambda: [])
    with pytest.raises(RuntimeError, match="No WSL distribution"):
        trainenv.save("wsl")
    with pytest.raises(RuntimeError, match="Unknown"):
        trainenv.save("mac")
    assert trainenv.save("windows")["backend"] == "windows" and saved["train"]["backend"] == "windows"


def test_a_stopped_wsl_job_kills_the_linux_process(monkeypatch):
    killed = []
    monkeypatch.setattr(trainenv, "stop_pid", lambda pidfile, cfg=None: killed.append(pidfile))
    job = train.Job("train", {"name": "t", "wsl_pidfile": "/tmp/flintbox-x.pid"})
    job.stop()
    assert killed == ["/tmp/flintbox-x.pid"] and job.status == "stopped"
