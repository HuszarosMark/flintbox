"""Readings for the performance bar above the chat: graphics card, main memory and processor.

They come straight from the operating system and the NVIDIA driver (NVML, part of every driver), without starting a program:
one reading takes about a millisecond. Taken only while a page asks for them. What cannot be read is None.
"""
from __future__ import annotations

import ctypes
import os
import threading
import time
from pathlib import Path

from . import memplan
from .config import IS_WIN

_lock = threading.Lock()
_cpu = {"t": 0.0, "idle": 0, "total": 0, "load": None}
_nvml = None  # None: not tried yet, False: no NVIDIA driver
_mts: dict = {"v": 0, "asked": False}


# ------------------------------------------------------------------ graphics card
class _Memory(ctypes.Structure):
    _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


class _Load(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


def _driver():
    global _nvml
    if _nvml is None:
        try:
            lib = ctypes.WinDLL("nvml.dll") if IS_WIN else ctypes.CDLL("libnvidia-ml.so.1")
            _nvml = lib if lib.nvmlInit_v2() == 0 else False
        except (OSError, AttributeError):
            _nvml = False
    return _nvml


def gpu() -> dict | None:
    """The first NVIDIA card: {"name", "used", "total" (bytes), "load" (%), "temp" (°C)}"""
    lib = _driver()
    if not lib:
        return None
    card, m, u, t = ctypes.c_void_p(), _Memory(), _Load(), ctypes.c_uint()
    if lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(card)) or lib.nvmlDeviceGetMemoryInfo(card, ctypes.byref(m)):
        return None
    name = ctypes.create_string_buffer(96)
    lib.nvmlDeviceGetName(card, name, 96)
    return {"name": name.value.decode("utf-8", "replace"), "used": m.used, "total": m.total,
            "load": u.gpu if lib.nvmlDeviceGetUtilizationRates(card, ctypes.byref(u)) == 0 else None,
            "temp": t.value if lib.nvmlDeviceGetTemperature(card, 0, ctypes.byref(t)) == 0 else None}


# ------------------------------------------------------------------ processor and main memory
def _times() -> tuple[int, int] | None:
    """(idle, total) time of all processor cores since the start of the computer."""
    if IS_WIN:
        idle, kernel, user = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return None
        return idle.value, kernel.value + user.value  # kernel time contains the idle time
    try:
        v = [int(x) for x in Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:9]]
        return v[3] + v[4], sum(v)
    except (OSError, ValueError, IndexError):
        return None


def cpu() -> float | None:
    """Load of the whole processor in % since the last reading (a second page asking at once gets the same value)."""
    if time.monotonic() - _cpu["t"] < 0.4:
        return _cpu["load"]
    now = _times()
    if not now:
        return None
    idle, total = now[0] - _cpu["idle"], now[1] - _cpu["total"]
    first = not _cpu["t"]
    _cpu.update(t=time.monotonic(), idle=now[0], total=now[1])
    if not first and total > 0:
        _cpu["load"] = round(max(0.0, min(100.0, 100 * (1 - idle / total))), 1)
    return _cpu["load"]


def ram_mts() -> int:
    """The speed the memory runs at (MT/s, "3200"). Windows takes seconds to tell, so it is asked once, in the background."""
    if not _mts["asked"]:
        _mts["asked"] = True

        def ask():
            from .polystrata import ram_mts as read
            _mts["v"] = read()
        threading.Thread(target=ask, daemon=True).start()
    return _mts["v"]


def snapshot() -> dict:
    with _lock:
        r = memplan.ram()
        return {"cpu": {"load": cpu(), "threads": os.cpu_count() or 0}, "gpu": gpu(),
                "ram": {"used": r["total"] - r["available"], "total": r["total"], "mts": ram_mts()} if r["total"] else None}
