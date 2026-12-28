"""Model engines, downloads and rented machines: regressions."""
# ruff: noqa: F811
from __future__ import annotations
import asyncio
import json
from flintbox import rented, train
from test_engine_lifecycle import REAL_BUSY, REAL_HEALTHY, REAL_START, reply, server  # noqa: F401
from test_engine_memory import FakeProc, fake  # noqa: F401
from test_polystrata import NEWER, install, poly, source_zip  # noqa: F401
from test_rented import cfg, crash, metrics, pod, until  # noqa: F401
from fake_machine import add


def test_stop_and_close_ends_a_paid_training(run, pod, monkeypatch):  # noqa: F811
    """A run the user stopped must end on the rented machine too, also when Flintbox is closed right after Stop."""
    async def go():
        job = adapt_start(cfg(add(), max_steps=2000))
        await until(lambda: any(m["event"] == "step" for m in metrics(job)), "it did not start")
        monkeypatch.setattr(rented, "POLL", 6.0)  # the real value: Flintbox asks the machine every six seconds
        await asyncio.sleep(0.6)
        train.stop_job(job.id)
        await crash(job)  # rented.close(), as the program does at its end
        rented.reattach()  # and the program is opened again
        if job.id in train.JOBS_LIVE:
            await asyncio.wait({train.JOBS_LIVE[job.id].task}, timeout=20)
        await asyncio.sleep(3)
        sf = pod.root / "jobs" / job.cfg["attempt"] / "state.json"
        return json.loads(sf.read_text())["state"], train.job_info(job.id)["status"]
    there, here = run(go())
    assert there != "running", f"here the run is '{here}', on the paid machine it is '{there}' and goes on to the time limit"


def adapt_start(c):
    from flintbox import adapt
    return adapt.start(c)
