"""Installer and settings of the page: regressions."""
from flintbox import config, server


def page_saves(monkeypatch, run, change):
    """The page has its copy of the settings, `change` happens through another endpoint, the page then picks a model."""
    async def nothing(*_):
        return None
    monkeypatch.setattr(server, "_sync_connectors", nothing)
    before = config.load()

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
