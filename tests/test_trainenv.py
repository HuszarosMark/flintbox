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
    assert cmds[0][-1] == trainenv.BUILD_TOOLS and "apt-get install" in text and "python3.12-dev" in text  # for Triton
    assert "astral.sh/uv/install.sh" in cmds[1][-1] and "$HOME/.flintbox/train-env" in text
    assert "download.pytorch.org/whl/cu128" in text and "liger-kernel" in text and "bitsandbytes" in text
    assert "sudo" not in text  # apt only runs as root (Flintbox's own distribution); elsewhere the kernels stay off


def test_wsl_unavailable(monkeypatch):
    monkeypatch.setattr(trainenv, "_wsl_exe", lambda: None)
    st = trainenv.wsl_status()
    assert st["available"] is False and st["distros"] == [] and st["own"] == "FlintboxTrain"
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


def test_flintbox_gets_its_own_distribution_where_you_choose(monkeypatch):
    monkeypatch.setattr(trainenv, "_wsl_exe", lambda: "wsl.exe")
    monkeypatch.setattr(trainenv, "distros", lambda: ["Ubuntu"])  # the user's own one is never used for this
    cmds = trainenv.install_cmds("cuda", trainenv.DISTRO_NAME, location=r"D:\Flintbox\WSL")
    assert cmds[0] == ["wsl.exe", "--install", "Ubuntu-24.04", "--name", "FlintboxTrain", "--location", r"D:\Flintbox\WSL",
                       "--no-launch", "--web-download"]
    assert all(c[:3] == ["wsl.exe", "-d", "FlintboxTrain"] for c in cmds[1:])
    monkeypatch.setattr(trainenv, "distros", lambda: ["Ubuntu", "FlintboxTrain"])
    assert trainenv.install_cmds("cuda", "FlintboxTrain")[0][-1] == trainenv.BUILD_TOOLS  # already there: no --install
    with pytest.raises(RuntimeError, match="folder on a drive"):
        trainenv.create_cmd("relative/path")


def test_flintbox_distribution_is_preferred(monkeypatch):
    monkeypatch.setattr(trainenv, "settings", lambda cfg=None: {"backend": "wsl", "distro": ""})
    monkeypatch.setattr(trainenv, "distros", lambda: ["Ubuntu", "FlintboxTrain"])
    assert trainenv.distro() == "FlintboxTrain"
    monkeypatch.setattr(trainenv, "distros", lambda: ["Ubuntu"])
    assert trainenv.distro() == "Ubuntu"


def test_the_label_of_the_list_is_never_used_as_a_name(monkeypatch):
    """0.17.0 sent "FlintboxTrain (Flintbox's own)" to wsl.exe: WSL_E_DISTRO_NOT_FOUND."""
    label = "FlintboxTrain (Flintbox's own)"
    saved = {}
    monkeypatch.setattr("flintbox.config.save", lambda cfg: saved.update(cfg))
    monkeypatch.setattr(trainenv, "distros", lambda: ["Ubuntu", "FlintboxTrain"])
    assert trainenv.settings({"train": {"backend": "wsl", "wsl_distro": label}})["distro"] == "FlintboxTrain"
    trainenv.save("wsl", label)
    assert saved["train"]["wsl_distro"] == "FlintboxTrain"
    assert trainenv.bare_name("Ubuntu") == "Ubuntu" and trainenv.bare_name("") == ""


def test_setting_up_an_unknown_distribution_says_so(monkeypatch):
    monkeypatch.setattr(trainenv, "_wsl_exe", lambda: "wsl.exe")
    monkeypatch.setattr(trainenv, "distros", lambda: ["Ubuntu"])
    with pytest.raises(RuntimeError, match="no WSL distribution called"):
        train.start_install("cuda", "wsl", "Debian")


def test_backend_default_follows_what_setup_installed(monkeypatch, tmp_path):
    monkeypatch.setattr(train, "ENV_DIR", tmp_path / "none")  # no Windows environment
    monkeypatch.setattr(trainenv, "distros", lambda: ["FlintboxTrain"])
    assert trainenv.settings({"train": {}})["backend"] == "wsl"  # only WSL was installed
    monkeypatch.setattr(trainenv, "distros", lambda: [])
    assert trainenv.settings({"train": {}})["backend"] == "windows"
    assert trainenv.settings({"train": {"backend": "windows"}})["backend"] == "windows"  # a choice stays


def test_new_distribution_goes_to_a_roomy_non_system_drive():
    loc = trainenv.default_location()
    assert loc.endswith(("Flintbox\\WSL", "wsl")) and not loc.upper().startswith("C:\\FLINTBOX")


def test_setup_and_app_install_the_same_packages():
    spec = train.install_spec()
    assert spec["wsl_distro"] == trainenv.DISTRO_NAME and spec["wsl_image"] == "Ubuntu-24.04"
    assert set(trainenv.WSL_PKGS_EXTRA) <= set(spec["wsl_extra"])


def test_setup_script_escapes_quotes_for_windows_powershell():
    """The installer runs setup-train-env.ps1 with Windows PowerShell 5.1, which passes embedded double quotes to
    wsl.exe unescaped – the shell scripts (with quotes, like BUILD_TOOLS) then break."""
    from pathlib import Path
    ps1 = (Path(__file__).parent.parent / "packaging" / "setup-train-env.ps1").read_text(encoding="utf-8-sig")
    assert "PSVersion.Major -lt 7" in ps1 and "-replace '\"', '\\\"'" in ps1
    assert '"' in trainenv.BUILD_TOOLS  # the case that broke


@pytest.mark.parametrize("path, far", [(r"\\nas\models", True), ("//nas/models", True), (r"\\?\UNC\nas\models", True), (r"C:\models", False), (r"\\?\C:\models", False),
                                       ("", False), (None, False), ("Qwen/Qwen3-4B", False), ("/mnt/c/x", False)])
def test_folders_on_another_computer(path, far):
    assert trainenv.on_network(path) is far


@pytest.mark.parametrize("where", ["output_root", "data_dir", "base_model"])
def test_a_training_in_wsl_refuses_a_network_folder(monkeypatch, tmp_path, where):
    """Linux took \\nas\models for a file name: hours of training went to an oddly named folder, and the run seemed to have no result."""
    from flintbox import policy, train
    monkeypatch.setattr(trainenv, "ready", lambda *a: True)
    monkeypatch.setattr(policy, "check_model", lambda *a: None)
    monkeypatch.setattr(trainenv, "is_wsl", lambda cfg=None: True)
    before = {p.name for p in train.JOBS.glob("*")} if train.JOBS.exists() else set()
    made = []
    monkeypatch.setattr(train, "Job", lambda *a, **k: made.append(a) or 1 / 0)
    cfg = {"name": "t", "base_model": "Qwen/Qwen3-4B", "data_dir": str(tmp_path), "output_root": str(tmp_path), where: r"\\nas.invalid\models"}
    with pytest.raises(RuntimeError, match="network folder"):
        train.start_train(cfg)
    assert not made and ({p.name for p in train.JOBS.glob("*")} if train.JOBS.exists() else set()) == before
    monkeypatch.setattr(trainenv, "is_wsl", lambda cfg=None: False)  # the environment in Windows can use it
    if where != "output_root":
        with pytest.raises(ZeroDivisionError):
            train.start_train(cfg)
