"""Lightweight in-process background tasks with progress (indexing, downloads, dataset generation)."""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Awaitable, Callable

log = logging.getLogger("flintbox.tasks")


class Task:
    def __init__(self, kind: str, title: str, ref: str = ""):
        self.id = uuid.uuid4().hex[:10]
        self.kind, self.title, self.ref = kind, title, ref
        self.status = "running"  # running | done | failed | stopped
        self.done, self.total = 0, 0
        self.unit = ""  # "" (items) or "B" (bytes)
        self.detail = ""
        self.note = ""  # what is wrong at the moment, e.g. a connection that is being tried again
        self.again: dict | None = None  # downloads: what to ask for to continue it
        self.error = ""
        self.result: dict = {}
        self.started, self.ended = time.time(), None
        self.cancelled = False
        self.to_engine = False  # downloads: add the GGUF to the Flintbox engine when it is there
        self._task: asyncio.Task | None = None

    def progress(self, done=None, total=None, detail=None):
        if done is not None:
            self.done = done
        if total is not None:
            self.total = total
        if detail is not None:
            self.detail = detail

    def check(self):
        if self.cancelled:
            raise asyncio.CancelledError()

    def info(self) -> dict:
        return {"id": self.id, "kind": self.kind, "title": self.title, "ref": self.ref, "status": self.status,
                "done": self.done, "total": self.total, "unit": self.unit, "detail": self.detail, "note": self.note, "again": self.again,
                "error": self.error, "result": self.result, "started": self.started, "ended": self.ended}


TASKS: dict[str, Task] = {}


def start(kind: str, title: str, fn: Callable[[Task], Awaitable[dict | None]], ref: str = "") -> Task:
    t = Task(kind, title, ref)
    TASKS[t.id] = t

    async def run():
        try:
            t.result = (await fn(t)) or {}
            t.status = "done"
        except asyncio.CancelledError:
            t.status = "stopped"
        except Exception as e:  # noqa: BLE001
            log.exception("task %s failed", title)
            t.status, t.error = "failed", str(e) or e.__class__.__name__
        t.ended = time.time()

    t._task = asyncio.create_task(run())
    # keep the registry small
    if len(TASKS) > 80:
        for k in [k for k, v in TASKS.items() if v.status != "running"][:20]:
            TASKS.pop(k, None)
    return t


def running(kind: str, ref: str) -> Task | None:
    return next((t for t in TASKS.values() if t.kind == kind and t.ref == ref and t.status == "running"), None)


def stop(tid: str):
    t = TASKS.get(tid)
    if t and t.status == "running":
        t.cancelled = True
        if t._task:
            t._task.cancel()


def listing(kind: str | None = None) -> list[dict]:
    return [t.info() for t in sorted(TASKS.values(), key=lambda t: -t.started) if not kind or t.kind == kind]
