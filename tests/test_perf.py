"""perf: the readings of the performance bar above the chat."""
import time

import pytest

from flintbox import memplan, perf

GB = 2 ** 30


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(perf, "_cpu", {"t": 0.0, "idle": 0, "total": 0, "load": None})
    monkeypatch.setattr(perf, "_mts", {"v": 3200, "asked": True})


def test_a_reading_has_every_part(monkeypatch):
    monkeypatch.setattr(memplan, "ram", lambda: {"total": 16 * GB, "available": 6 * GB})
    r = perf.snapshot()
    assert r["ram"] == {"used": 10 * GB, "total": 16 * GB, "mts": 3200}
    assert r["cpu"]["threads"] >= 1 and set(r) == {"cpu", "gpu", "ram"}


def test_processor_load_is_the_difference_between_two_readings(monkeypatch):
    times = iter([(1000, 2000), (1025, 2100)])
    monkeypatch.setattr(perf, "_times", lambda: next(times))
    assert perf.cpu() is None  # one reading says nothing yet
    perf._cpu["t"] = time.monotonic() - 1
    assert perf.cpu() == 75.0
    assert perf.cpu() == 75.0  # asked again at once: the same value, no new reading


def test_without_an_nvidia_card(monkeypatch):
    monkeypatch.setattr(perf, "_nvml", False)
    assert perf.gpu() is None and perf.snapshot()["gpu"] is None


def test_unreadable_memory_is_left_out(monkeypatch):
    monkeypatch.setattr(memplan, "ram", lambda: {"total": 0, "available": 0})
    assert perf.snapshot()["ram"] is None
