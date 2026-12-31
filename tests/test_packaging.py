"""Installer and settings of the page: regressions."""
import copy
import re
from pathlib import Path
import flintbox
from flintbox import config, server
ROOT = Path(flintbox.__file__).parent.parent


def page_saves(monkeypatch, run, change):
    """The page has its copy of the settings, `change` happens through another endpoint, the page then picks a model."""
    async def nothing(*_):
        return None
    monkeypatch.setattr(server, "_sync_connectors", nothing)
    before = copy.deepcopy(config.load())

    async def go():
        copy = await server.get_config()
        await change()
        copy["active"] = {"provider": "ollama", "model": "m"}
        await server.put_config(copy)
        return config.load()
    try:
        return run(go())
    finally:
        config.save(before)


def test_a_plugin_installed_meanwhile_survives_choosing_a_model(monkeypatch, run):
    async def install():  # what plugins.install writes
        cfg = config.masked(config.load())
        cfg["plugins"] = {"demo": {"id": "demo@x", "enabled": True, "path": "p"}}
        config.save(cfg)
    assert "demo" in page_saves(monkeypatch, run, install)["plugins"]


def test_daily_backups_switched_off_stay_off(monkeypatch, run):
    async def off():
        await server.data_settings({"daily": False})
    assert page_saves(monkeypatch, run, off)["backups"]["daily"] is False


def test_a_program_taken_out_on_reinstall_loses_its_shortcuts():
    iss = (ROOT / "packaging" / "flintbox.iss").read_text("utf-8-sig")
    deleted = iss.split("[InstallDelete]")[1].split("[Icons]")[0]
    for name in re.findall(r'^Name: "\{autoprograms\}\\([^"]+)"', iss, re.M):
        assert f"{{autoprograms}}\\{name}.lnk" in deleted, f"the Start menu entry of {name} stays and leads nowhere"


def test_the_last_page_of_the_setup_offers_every_installed_program():
    iss = (ROOT / "packaging" / "flintbox.iss").read_text("utf-8-sig")
    run = re.findall(r'^Filename: "\{app\}\\([^"]+)\.exe".*?Components: ([^;]+); Flags: ([^\r\n]+)', iss.split("[Run]")[1].split("[Code]")[0], re.M)
    programs = dict(re.findall(r'\\([^"\\]+)\.exe"; DestDir: "\{app\}"; Components: (\w+)', iss))
    assert len(programs) == 5
    for chosen in ({"core", "rag", "dataprep", "modelbuilder", "serve"}, {"core", "rag"}, {"serve"}, {"core", "serve"}, {"rag", "serve"}):
        shown = [(name, "unchecked" in flags) for name, when, flags in run
                 if all((part.removeprefix("not ") in chosen) != part.startswith("not ") for part in when.split(" and "))]
        assert sorted(n for n, _ in shown) == sorted(n for n, c in programs.items() if c in chosen)  # each of them, once
        first = "Flintbox" if "core" in chosen else "Flintbox Serve"
        assert [n for n, unchecked in shown if not unchecked] == [first]  # one starts unless the user changes it


def test_an_installation_for_all_users_goes_where_all_can_read_it():
    """Setup offers "for all users", but put the program into the profile of one: the shortcuts of the others led nowhere."""
    iss = (ROOT / "packaging" / "flintbox.iss").read_text("utf-8-sig")
    assert re.search(r"^DefaultDirName=(.*?)\s*$", iss, re.M)[1] == r"{autopf}\Flintbox"
    for section in ("[Files]", "[Icons]"):  # and nothing of the program goes into a folder of one user by name
        body = iss.split(section)[1].split("\n[")[0]
        assert not re.search(r"\{(?:localappdata|userappdata|userpf|userprograms|userdesktop)\}", body), section
