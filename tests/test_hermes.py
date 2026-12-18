"""Long-term memory, own skills and session notes (the Hermes tools)."""
from __future__ import annotations

import pytest

from flintbox import store
from flintbox.tools import ToolError
from flintbox.tools import hermes


@pytest.fixture(autouse=True)
def clean_memory():
    for t in ("memory", "user"):
        hermes.mem_path(t).unlink(missing_ok=True)
    yield


def test_memory_add_replace_remove(ctx, run):
    run(hermes.memory(ctx, "add", "user", content="Prefers metric units"))
    run(hermes.memory(ctx, "add", "user", content="Writes Python"))
    assert run(hermes.memory(ctx, "add", "user", content="Writes Python")) == "Already stored."
    assert hermes.mem_entries("user") == ["Prefers metric units", "Writes Python"]

    run(hermes.memory(ctx, "replace", "user", content="Writes Python and Rust", old_text="Python"))
    assert hermes.mem_entries("user")[1] == "Writes Python and Rust"
    run(hermes.memory(ctx, "remove", "user", old_text="metric"))
    assert hermes.mem_entries("user") == ["Writes Python and Rust"]
    assert hermes.mem_entries("memory") == [], "targets are separate files"


def test_memory_errors(ctx, run):
    with pytest.raises(ToolError):
        run(hermes.memory(ctx, "add", "memory", content="  "))
    with pytest.raises(ToolError, match="not found"):
        run(hermes.memory(ctx, "remove", "memory", old_text="nothing like this"))
    with pytest.raises(ToolError, match="limit"):
        run(hermes.memory(ctx, "add", "user", content="x" * (hermes.MEM_LIMITS["user"] + 1)))
    assert hermes.mem_entries("user") == [], "an over-limit write changes nothing"


def test_skill_lifecycle(ctx, run):
    run(hermes.skill_manage(ctx, "create", "Release Checklist!", description="before tagging",
                            content="1. bump version\n2. changelog"))
    skills = hermes.all_skills()
    assert "release-checklist" in skills and skills["release-checklist"]["description"] == "before tagging"
    run(hermes.skill_manage(ctx, "patch", "release-checklist", old_text="bump version", new_text="bump the version"))
    assert "bump the version" in run(hermes.skill_view(ctx, "release-checklist"))
    run(hermes.skill_manage(ctx, "delete", "release-checklist"))
    assert "release-checklist" not in hermes.all_skills()


def test_skill_name_cannot_be_empty(ctx, run):
    # an empty name would mean the skills folder itself
    with pytest.raises(ToolError):
        run(hermes.skill_manage(ctx, "delete", "///"))


def test_frontmatter():
    meta, body = hermes.parse_frontmatter("---\nname: x\ndescription: does y\n---\n\nBody text\n")
    assert meta == {"name": "x", "description": "does y"} and body.strip() == "Body text"
    meta, body = hermes.parse_frontmatter("no header")
    assert meta == {} and body == "no header"


def test_session_notes(ctx, run):
    assert run(hermes.session_notes(ctx, "get")) == "(empty)"
    run(hermes.session_notes(ctx, "set", "goal: ship"))
    run(hermes.session_notes(ctx, "append", "blocked on CI"))
    assert run(hermes.session_notes(ctx, "get")) == "goal: ship\nblocked on CI"
    assert store.get_session(ctx.session_id)["meta"]["notes"] == "goal: ship\nblocked on CI"
    with pytest.raises(ToolError):
        run(hermes.session_notes(ctx, "set", "x" * 4001))


def test_todo_write_accepts_json_text(ctx, run):
    out = run(hermes.todo_write(ctx, '[{"content": "a", "status": "done"}, {"content": "b", "status": "pending"}]'))
    assert out == "Plan updated (1 open)."
    assert len(store.get_session(ctx.session_id)["meta"]["todos"]) == 2
