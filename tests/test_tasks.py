"""Background tasks: results, failures, stopping, lookup."""
from __future__ import annotations

import asyncio

from flintbox import tasks


def test_task_lifecycle(run):
    async def scenario():
        async def ok(t):
            t.progress(1, 2, "half")
            return {"n": 1}

        async def boom(t):
            raise ValueError("bad input")

        async def slow(t):
            await asyncio.sleep(30)

        a = tasks.start("demo", "ok", ok, ref="r1")
        b = tasks.start("demo", "boom", boom, ref="r2")
        c = tasks.start("demo", "slow", slow, ref="r3")
        await asyncio.wait({a._task, b._task})
        assert (a.status, a.result, a.done, a.total, a.detail) == ("done", {"n": 1}, 1, 2, "half")
        assert (b.status, b.error) == ("failed", "bad input")
        assert tasks.running("demo", "r3") is c and tasks.running("demo", "r1") is None
        tasks.stop(c.id)
        await asyncio.wait({c._task})
        assert c.status == "stopped" and c.ended
        kinds = {i["id"] for i in tasks.listing("demo")}
        assert {a.id, b.id, c.id} <= kinds
        assert all(i["kind"] == "demo" for i in tasks.listing("demo"))

    run(scenario())
