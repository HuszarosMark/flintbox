"""docs/api.md promises routes and events to scripts: they must exist."""
from __future__ import annotations

import re
from pathlib import Path

from flintbox import server

DOC = (Path(__file__).resolve().parent.parent / "docs" / "api.md").read_text(encoding="utf-8")


def test_every_route_on_the_page_exists():
    same = lambda path: re.sub(r"\{\w+\}", "{}", path)  # {sid} on the server is {id} on the page
    have = {(m, same(r.path)) for r in server.app.routes for m in getattr(r, "methods", None) or ()}
    have |= {("WS", same(r.path)) for r in server.app.routes if r.__class__.__name__ == "APIWebSocketRoute"}
    named = re.findall(r"`(GET|POST|PUT|PATCH|DELETE) (/api/[^`\s]+)`", DOC)
    assert len(named) >= 20
    missing = [f"{m} {p}" for m, p in named if (m, same(p)) not in have]
    assert not missing, missing
    assert ("WS", "/ws/{}") in have and "/ws/{id}" in DOC


def test_the_events_on_the_page_are_sent():
    source = "".join((Path(server.__file__).parent / f).read_text(encoding="utf-8") for f in ("agent.py", "server.py", "llm.py"))
    part = DOC[DOC.index("You receive"):DOC.index("Approvals follow")]
    for ev in re.findall(r"`([a-z_]+)`", part):
        if ev in ("delta", "tool", "args", "reason", "guard"):
            continue
        assert f'"{ev}"' in source, ev
