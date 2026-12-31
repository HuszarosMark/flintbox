"""store: sessions, messages, full-text search and file checkpoints (undo)."""
from flintbox import store


def test_session_lifecycle(workspace):
    s = store.create_session(str(workspace), "First", meta={"persona": "x"})
    assert store.get_session(s["id"])["title"] == "First"
    store.update_session(s["id"], title="Renamed", meta={"notes": "n"})
    got = store.get_session(s["id"])
    assert got["title"] == "Renamed" and got["meta"]["notes"] == "n" and got["meta"]["persona"] == "x"
    assert any(x["id"] == s["id"] for x in store.list_sessions())
    store.delete_session(s["id"])
    assert store.get_session(s["id"]) is None


def test_messages_and_search(workspace):
    s = store.create_session(str(workspace), "Search me")
    store.add_message(s["id"], {"role": "user", "content": "How do zeppelins float?"}, 1)
    store.add_message(s["id"], {"role": "assistant", "content": "With lifting gas."}, 1)
    assert [m["role"] for m in store.get_messages(s["id"])] == ["user", "assistant"]
    hits = store.search("zeppelins")
    assert any(h.get("session_id", h.get("id")) == s["id"] or s["id"] in str(h) for h in hits)


def test_truncate_messages_drops_later_turns(workspace):
    s = store.create_session(str(workspace))
    for turn in (1, 2, 3):
        store.add_message(s["id"], {"role": "user", "content": f"turn {turn}"}, turn)
    store.truncate_messages(s["id"], 2)
    assert [m["content"] for m in store.get_messages(s["id"])] == ["turn 1"]


def test_rewind_restores_changed_and_removes_created_files(workspace):
    s = store.create_session(str(workspace))
    existing, created = workspace / "a.txt", workspace / "new.txt"
    existing.write_text("original", encoding="utf-8")
    store.checkpoint(s["id"], 1, existing)
    store.checkpoint(s["id"], 1, created)
    existing.write_text("changed", encoding="utf-8")
    created.write_text("made by the agent", encoding="utf-8")
    assert sorted(store.changed_files(s["id"], 1)) == sorted([str(existing), str(created)])
    restored = store.rewind(s["id"], 1)
    assert existing.read_text(encoding="utf-8") == "original"
    assert not created.exists()
    assert len(restored) == 2


def test_search_is_not_filled_by_the_present_conversation(workspace, ctx, run, monkeypatch):
    """What was agreed earlier is found, however often the word is in this conversation, or in those of the other program."""
    from flintbox import apps, server
    from flintbox.tools import hermes
    old = store.create_session(str(workspace), "Old one")["id"]
    kb = store.create_session(str(workspace), "RAG one", meta={"app": "rag"})["id"]
    store.add_message(old, {"role": "user", "content": "The zirconpump has its bearing changed every 4000 hours, as we agreed after long talks with the maker."}, 1)
    for i in range(130):
        store.add_message(ctx.session_id, {"role": "user", "content": f"zirconpump {i}"}, i)
        store.add_message(kb, {"role": "user", "content": f"zirconpump {i}"}, i)
    hits = store.search("zirconpump", limit=10, exclude=ctx.session_id, rag=False)
    assert [h["session_id"] for h in hits] == [old]
    assert len(store.search("zirconpump", limit=7)) == 7 and store.search("") == []
    monkeypatch.setattr(apps, "APP", "rag")
    assert {h["session_id"] for h in run(server.search("zirconpump"))} == {kb}
    monkeypatch.setattr(apps, "APP", "core")
    assert kb not in {h["session_id"] for h in run(server.search("zirconpump"))}
    store.delete_session(kb)
    assert "4000" in run(hermes.session_search(ctx, "zirconpump"))
