"""Synthetic demo data for the user-manual screenshots.

Everything here is invented: a small Python project ("pump-monitor") to work on, a pumping-station handbook to turn
into a knowledge base, and a Flintbox data folder whose only model connection is the scripted mock server.
Nothing is read from the real ~/.flintbox.

    uv run python scripts/manuals/demo_data.py <demo-root> <mock-port>
"""
from __future__ import annotations

import json
import math
import os
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

PROJECT = {
    "README.md": """# pump-monitor

Reads flow and pressure sensors in a pumping station, starts and stops the pumps, and raises alarms.

## Run

    uv sync
    uv run python -m pump --config station.toml

## Layout

- `pump/controller.py` – sensor loop and start/stop decisions
- `pump/units.py` – flow unit conversions
- `pump/alarms.py` – dry-run and over-pressure alarms
- `tests/` – pytest tests
""",
    "pyproject.toml": """[project]
name = "pump-monitor"
version = "0.3.1"
requires-python = ">=3.11"
dependencies = ["tomli-w>=1.0"]

[dependency-groups]
dev = ["pytest>=8"]
""",
    "station.toml": """[station]
name = "North reservoir"
pumps = 2

[limits]
max_flow = 180.0      # m3/h
dry_run_flow = 27.0   # 15 % of rated flow
max_pressure = 6.5    # bar
""",
    "pump/__init__.py": "",
    "pump/__main__.py": """from .controller import main

main()
""",
    "pump/controller.py": """\"\"\"Sensor loop: read the sensors every second and decide when a pump runs.\"\"\"
import logging
import time

from .alarms import check_alarms

MAX_FLOW = 180.0  # m3/h
log = logging.getLogger("pump")


class SensorError(ValueError):
    pass


def read_flow(sensor):
    return sensor.value()


def step(station):
    flow = read_flow(station.flow_sensor)
    pressure = station.pressure_sensor.value()
    for alarm in check_alarms(flow, pressure, station.limits):
        log.warning("alarm: %s", alarm)
        station.stop_pumps()
    if station.level_high() and not station.running:
        station.start_pump()


def main():
    from .station import Station
    station = Station.from_config("station.toml")
    while True:
        step(station)
        time.sleep(1)
""",
    "pump/units.py": """\"\"\"Flow unit conversions.\"\"\"
M3H_PER_LS = 3.6
M3H_PER_GPM = 0.227124


def ls_to_m3h(ls: float) -> float:
    return ls * M3H_PER_LS


def m3h_to_ls(m3h: float) -> float:
    return m3h / M3H_PER_LS


def gpm_to_m3h(gpm: float) -> float:
    return gpm * M3H_PER_GPM
""",
    "pump/alarms.py": """\"\"\"Dry-run and over-pressure alarms.\"\"\"


def check_alarms(flow, pressure, limits):
    alarms = []
    if flow < limits["dry_run_flow"]:
        alarms.append("dry run")
    if pressure > limits["max_pressure"]:
        alarms.append("over pressure")
    return alarms
""",
    "tests/test_units.py": """from pump.units import gpm_to_m3h, ls_to_m3h, m3h_to_ls


def test_ls_round_trip():
    assert m3h_to_ls(ls_to_m3h(12.5)) == 12.5


def test_gpm():
    assert round(gpm_to_m3h(100), 2) == 22.71
""",
}

HANDBOOK = {
    "01 Dry-run protection.md": """# Dry-run protection

A centrifugal pump must never run without water. The controller treats a flow below **15 % of the rated flow for
more than 10 seconds** as a dry run and stops the pump.

## After a dry-run trip

1. Check that the suction valve is fully open.
2. Clean the suction strainer; a blocked strainer is the most common cause.
3. Check the wet-well level on the panel.

Never bypass the dry-run protection to keep a pump running: the mechanical seal is destroyed within minutes.
""",
    "02 Venting and restart.md": """# Venting the pump and restarting

Air in the pump casing is the second most common cause of a dry-run alarm.

1. Open the air release valve on top of the pump casing.
2. Wait until water comes out without bubbles, then close it.
3. Reset the alarm on the panel.

A pump may be restarted **at most 3 times per hour**. More frequent starts overheat the motor windings.
""",
    "03 Level sensors.md": """# Level sensors in the wet well

Each wet well has an ultrasonic level sensor and two float switches (high and low).

| Symptom | Likely cause |
|---|---|
| Dry-run alarm comes back within a minute | Stuck low float switch |
| Pump does not start although the level is high | Ultrasonic sensor covered with foam |
| Level jumps between two values | Sensor mounted too close to the inflow |

Clean the floats every three months and after every flood.
""",
    "04 Pressure limits.md": """# Pressure limits

The discharge line is rated for 10 bar. The controller stops the pumps at **6.5 bar** (over-pressure alarm) to
protect older pipe sections.

A pressure rise with falling flow usually means a closed or blocked valve downstream. Water hammer after a pump
stop is limited by the check valve's damper; inspect it yearly.
""",
    "05 Maintenance schedule.txt": """MAINTENANCE SCHEDULE - NORTH RESERVOIR PUMPING STATION

Weekly:    visual check, listen for bearing noise, read the hour counters
Monthly:   test the dry-run and over-pressure alarms with the test buttons
Quarterly: clean the float switches and the suction strainers
Yearly:    replace the mechanical seals on pumps above 4000 operating hours,
           inspect the check valve damper, calibrate the flow meters
""",
    "06 Commissioning checklist.md": """# Commissioning checklist

- [ ] Direction of rotation checked (bump test)
- [ ] Suction and discharge valves open
- [ ] Pump casing vented
- [ ] Dry-run alarm tested
- [ ] Over-pressure alarm tested at 6.5 bar
- [ ] Flow meter reading compared with a portable meter (within 3 %)
""",
}

# A larger collection for the knowledge graph: the operating instructions of the same invented water utility
OPERATIONS = {
    "Feed pumps.md": """# Feed pumps

## Starting

Open the suction valve before a feed pump starts. The frequency converter raises the speed within 30 seconds, so that no water hammer reaches the pressure pipe.

## Wear

A worn mechanical seal shows as a leak at the shaft of the feed pump. Replace the mechanical seal and check the bearing temperature after two hours.

## Spare parts

The mechanical seal of the feed pump has the order code MS-42, the bearing set BR-17. Both are kept in the spare parts store.
""",
    "Frequency converters.md": """# Frequency converters

## Settings

The frequency converter limits the motor current and the start ramp. Fault F0012 means overvoltage, fault F0030 a blocked fan.

## Energy

Below 60 % speed the frequency converter saves most of the energy consumption. The energy report compares the energy consumption of each feed pump per cubic metre.
""",
    "Bearings and lubrication.md": """# Bearings and lubrication

## Interval

Bearing temperature above 80 degrees stops the motor. Grease the bearing every 2000 operating hours; too much grease raises the bearing temperature as well.

## Vibration

The vibration sensor reports a worn bearing weeks before it fails. Compare the vibration sensor with the operating hours in the maintenance plan.
""",
    "Maintenance plan.md": """# Maintenance plan

## Work orders

Every task of the maintenance plan becomes a work order. The shift supervisor signs the work order when the spare parts store has delivered.

## Operating hours

The control system counts operating hours of motors, blowers and the emergency generator. The maintenance plan uses them, not the calendar.
""",
    "Chlorine dosing.md": """# Chlorine dosing

## Dosing

The dosing pump adds sodium hypochlorite behind the sand filter. The residual chlorine at the outlet must stay between 0.2 and 0.5 mg/l.

## Safety

Wear protective gloves and safety goggles when a container of sodium hypochlorite is changed. Sodium hypochlorite never meets acid.
""",
    "Sand filters.md": """# Sand filters

## Backwash

The sand filter is backwashed when the differential pressure reaches 0.4 bar. Backwash water goes to the settling tank, never into the clear water tank.

## Turbidity

Turbidity above 0.5 NTU behind the sand filter starts a backwash. The turbidity sensor is cleaned every week.
""",
    "Laboratory.md": """# Laboratory

## Samples

Take the water sample at the outlet of the clear water tank. The laboratory tests the water sample for coliform bacteria, residual chlorine and turbidity.

## Limits

When coliform bacteria are found, the laboratory informs the health authority on the same day and a second water sample is taken.
""",
    "Clear water tank.md": """# Clear water tank

## Level

The clear water tank holds the reserve for the night. The level sensor keeps it above 60 %, which is also the reserve for the fire service.

## Cleaning

The clear water tank is emptied and cleaned once a year. The laboratory releases it after two clean water samples without coliform bacteria.
""",
    "Leak detection.md": """# Leak detection

## Night flow

The night flow between 2 and 4 o'clock shows leaks in the pipe network. A rise of the night flow by 10 % starts a leak detection in that district meter area.

## Listening

Noise loggers on the valves of a district meter area listen for leaks. The acoustic correlator then finds the pipe burst to within a metre.
""",
    "Pipe network.md": """# Pipe network

## Areas

The pipe network has nine district meter areas, each with its own flow meter. The night flow of every district meter area is stored for five years.

## Repair

After a pipe burst the repair crew closes two gate valves, repairs the section and flushes it. The repair crew notes every gate valve in the network map.
""",
    "Emergency power.md": """# Emergency power

## Power failure

At a power failure the emergency generator starts within 15 seconds. The transfer switch connects the control system first, then one feed pump.

## Test run

The monthly test run of the emergency generator lasts 30 minutes under load. Diesel fuel for 48 hours is kept in the double-walled fuel tank.
""",
    "Control system.md": """# Control system

## Alarms

The control system sends an alarm to the on-call service by text message. When nobody confirms the alarm within 10 minutes, the shift supervisor is called.

## Access

Access to the control system needs a personal account and a hardware token. Remote access is open for the on-call service only.
""",
    "On-call service.md": """# On-call service

## Duty

The on-call service reaches the station within 45 minutes. It confirms the alarm in the control system and writes the shift log.

## Power failure

At a power failure the on-call service checks the emergency generator, the transfer switch and the fuel tank, and informs the shift supervisor.
""",
    "Water hammer.md": """# Water hammer

## Causes

A pump that stops suddenly, for example at a power failure, sends a water hammer through the pressure pipe. The air vessel takes up the water hammer.

## Check

Check the air vessel and the check valve every six months. A check valve that closes late can cause a pipe burst.
""",
}


QA = [
    ("How long may a pump run below the dry-run flow?", "At most 10 seconds below 15 % of the rated flow; then the controller stops it.", ["10 seconds", "15 %"]),
    ("How often may a pump be restarted after a trip?", "At most 3 times per hour, or the motor windings overheat.", ["3 times", "hour"]),
    ("At what pressure does the over-pressure alarm trip?", "At 6.5 bar, to protect the older pipe sections.", ["6.5 bar"]),
    ("What is the most common cause of a dry-run alarm?", "A blocked suction strainer; air in the pump casing is the second most common.", ["strainer"]),
    ("How do I vent the pump casing?", "Open the air release valve on top of the casing until water comes out without bubbles, then close it.", ["air release valve", "bubbles"]),
    ("When are the mechanical seals replaced?", "Yearly, on pumps above 4000 operating hours.", ["4000"]),
    ("The dry-run alarm comes back within a minute. Why?", "Most likely a stuck low float switch in the wet well.", ["float switch"]),
    ("How often are the float switches cleaned?", "Every three months and after every flood.", ["three months", "flood"]),
    ("What does a pressure rise with falling flow mean?", "Usually a closed or blocked valve downstream.", ["valve"]),
    ("How accurate must the flow meter be at commissioning?", "Within 3 % of a portable reference meter.", ["3 %"]),
    ("What is tested monthly?", "The dry-run and over-pressure alarms, with the test buttons.", ["dry-run", "over-pressure"]),
    ("Why must the dry-run protection never be bypassed?", "Without water the mechanical seal is destroyed within minutes.", ["seal"]),
]
# A few pages of a fictional controller manual: the web source of the demo Data Prep folder
WEB_PAGES = [
    ("https://docs.example-plc.com/manual/alarms", "Alarms – PC-200 pump controller",
     "The PC-200 raises the dry-run alarm when the measured flow stays below the dry-run threshold for longer than the "
     "configured delay. The default delay is 10 seconds. The alarm stops the pump and lights the red LED on the front "
     "panel. It must be acknowledged with the reset button before the pump can start again."),
    ("https://docs.example-plc.com/manual/restarts", "Restart limits – PC-200 pump controller",
     "To protect the motor, the PC-200 counts the starts of every pump. When a pump has been started three times in "
     "one hour, further starts are blocked until the hour has passed. The counter is shown on the status page."),
    ("https://docs.example-plc.com/manual/modbus", "Modbus registers – PC-200 pump controller",
     "The run hours of pump 1 are in holding register 40110, those of pump 2 in 40112. Both are 32-bit values in "
     "hours. The current flow is in input register 30020 in tenths of m3/h."),
]

SYSTEM = "You are the maintenance assistant of the North reservoir pumping station. Answer briefly and exactly."


def _sparse(path: Path, size: int):
    """A file that reports a realistic size but takes no disk space (NTFS sparse file); a small file if that fails."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"GGUF" if path.suffix == ".gguf" else b"\0")
    try:
        subprocess.run(["fsutil", "sparse", "setflag", str(path)], check=True, capture_output=True)
        with open(path, "r+b") as f:
            f.truncate(size)
    except (OSError, subprocess.CalledProcessError):
        pass


def _metrics(job_dir: Path, events: list[dict]):
    with open(job_dir / "metrics.jsonl", "w", encoding="utf-8") as f:
        for e in events:
            f.write(json.dumps(e) + "\n")


def seed_training(home: Path):
    """A dataset, a finished LoRA run, a test set with a scored run, and a finished build – all synthetic."""
    os.environ["FLINTBOX_HOME"] = str(home)
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from flintbox import evals, train

    train._dirs()
    rnd = random.Random(7)
    rows = []
    for q, a, _ in QA:
        rows.append({"messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": q},
                                  {"role": "assistant", "content": a}]})
    (train.DATASETS / "pump-station-qa.jsonl").write_text("\n".join(json.dumps(r) for r in rows * 4) + "\n",
                                                          encoding="utf-8")

    t0 = time.time() - 3 * 86400
    jid = "a1b2c3d4e5"
    jd = train.JOBS / jid
    out = jd / "out"
    (out / "adapter").mkdir(parents=True)
    gguf = out / "pump-assistant-Q4_K_M.gguf"
    cfg = {"name": "pump-assistant", "base_model": "Qwen/Qwen3-1.7B", "dataset": "pump-station-qa", "hf_dataset": "",
           "epochs": 2, "max_steps": 0, "learning_rate": 2e-4, "lora_r": 16, "lora_alpha": 32, "max_seq_len": 1024,
           "batch_size": 1, "grad_accum": 8, "load_in_4bit": True, "assistant_only_loss": True,
           "trust_remote_code": False, "gguf_quant": "Q4_K_M", "test_prompt": QA[0][0], "gguf": str(gguf)}
    (jd / "job.json").write_text(json.dumps({"id": jid, "kind": "train", "cfg": cfg, "status": "done",
                                             "started": t0, "ended": t0 + 1260}, indent=2), encoding="utf-8")
    steps = 12
    ev = [{"event": "start", "phase": "loading libraries", "t": t0},
          {"event": "env", "cuda": True, "gpu": "NVIDIA GeForce RTX 3060 Laptop GPU", "quant_4bit": True, "bf16": True},
          {"event": "data", "examples": len(rows) * 4, "avg_tokens": 96, "max_tokens": 141},
          {"event": "model", "trainable_params": 17432576, "total_params": 1738007552, "pct": 1.003},
          {"event": "phase", "phase": "training"}]
    for s in range(1, steps + 1):
        loss = 2.6 * math.exp(-s / 4.2) + 0.32 + rnd.uniform(-0.05, 0.05)
        ev.append({"event": "step", "step": s, "max_steps": steps, "loss": round(loss, 4), "lr": 2e-4 * (1 - s / steps),
                   "epoch": round(2 * s / steps, 3), "vram_gb": 3.71})
    ev += [{"event": "saved", "path": str(out / "adapter")},
           {"event": "sample", "prompt": QA[0][0], "output": QA[0][1]},
           {"event": "phase", "phase": "merging"}, {"event": "done"}]
    _metrics(jd, ev)
    (jd / "log.txt").write_text("Loading Qwen/Qwen3-1.7B in 4-bit (NF4)…\nTrainable parameters: 17.4M of 1.74B (1.00 %)\n"
                                "Training finished in 18 min.\nGGUF written: pump-assistant-Q4_K_M.gguf\n",
                                encoding="utf-8")
    (out / "adapter" / "adapter_config.json").write_text(json.dumps(
        {"base_model_name_or_path": "Qwen/Qwen3-1.7B", "r": 16, "lora_alpha": 32, "peft_type": "LORA",
         "target_modules": ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]}, indent=2),
        encoding="utf-8")
    _sparse(out / "adapter" / "adapter_model.safetensors", 69_800_000)
    _sparse(out / "adapter-lora.gguf", 35_100_000)
    _sparse(gguf, 1_107_000_000)

    prep_folder = seed_dataprep(home, jid, t0)
    cfg.update(method="qlora", data_dir=str(prep_folder), data_format="chat", dataset="", use_rslora=False)
    (jd / "job.json").write_text(json.dumps({"id": jid, "kind": "train", "cfg": cfg, "status": "done",
                                             "started": t0, "ended": t0 + 1260}, indent=2), encoding="utf-8")
    ev[2] = {"event": "data", "examples": 44, "avg_tokens": 96, "max_tokens": 141, "eval_examples": 4, "kind": "chat"}
    ev.insert(5, {"event": "eval", "when": "before", "loss": 2.412})
    ev.insert(-4, {"event": "eval", "when": "after", "loss": 0.618})
    _metrics(jd, ev)

    items = [{"prompt": q, "reference": a, "keywords": k} for q, a, k in QA[:6]]
    evals.save_set("pump-station-check", items, source="written by hand")
    base_answers = ["It should not run dry for long; check the manual.", "You can restart it when the alarm clears.",
                    "Pumps usually trip at around 10 bar.", "Usually air in the pipes.",
                    "Open a valve to let the air out.", "Seals are replaced when they leak."]
    rid = "e1f2a3b4c5"
    run = {"id": rid, "set": "pump-station-check", "max_new_tokens": 256, "status": "done", "started": t0 + 3600,
           "judge": False,
           "variants": [{"id": "base", "kind": "base", "label": "Base model", "base_model": "Qwen/Qwen3-1.7B"},
                        {"id": jid, "kind": "adapter", "label": "pump-assistant", "base_model": "Qwen/Qwen3-1.7B",
                         "path": str(out / "adapter")}],
           "results": []}
    for i, (q, a, _) in enumerate(QA[:6]):
        tuned = a if i != 3 else "A blocked suction strainer."
        run["results"].append({"item": i, "outputs": {
            "base": {"text": base_answers[i], "secs": round(rnd.uniform(1.1, 1.8), 2), "ref_nll": round(rnd.uniform(2.6, 3.2), 3)},
            jid: {"text": tuned, "secs": round(rnd.uniform(1.0, 1.6), 2), "ref_nll": round(rnd.uniform(0.7, 1.1), 3)}}})
    evals.score_run(run, evals.get_set("pump-station-check")["items"])
    (evals.RUNS / rid).mkdir(parents=True)
    (evals.RUNS / rid / "run.json").write_text(json.dumps(run, indent=1), encoding="utf-8")

    bid = "f6e5d4c3b2"
    bd = train.JOBS / bid
    bout = bd / "out"
    (bout / "model").mkdir(parents=True)
    bgguf = bout / "pump-mini-Q8_0.gguf"
    design = {"arch": "qwen35", "start": "inherit", "teacher": "Qwen/Qwen3.5-0.8B", "layers": 8}
    bcfg = {"name": "pump-mini", "base_model": "Qwen/Qwen3.5-0.8B", "design": design, "gguf_quant": "Q8_0",
            "gguf": str(bgguf)}
    (bd / "job.json").write_text(json.dumps({"id": bid, "kind": "build", "cfg": bcfg, "status": "done",
                                             "started": t0 + 86400, "ended": t0 + 86400 + 15.5 * 3600}, indent=2),
                                 encoding="utf-8")
    bev = [{"event": "phase", "phase": "choosing layers"}, {"event": "layers", "keep": [0, 1, 2, 3, 20, 21, 22, 23], "of": 24},
           {"event": "model", "params": 420_000_000, "layers": 8, "vocab": 248_077},
           {"event": "tokenize", "tokens": 105_000_000, "target": 105_000_000},
           {"event": "speed", "batch": 2, "accum": 16, "ckpt": True, "chunk": 4096,
            "trials": [{"batch": 1, "ckpt": True, "tok_s": 1730}, {"batch": 2, "ckpt": True, "tok_s": 2040},
                       {"batch": 4, "ckpt": True, "tok_s": None}]},
           {"event": "phase", "phase": "training"}]
    for s in range(1, 41):
        loss = 3.1 * math.exp(-s / 9) + 1.9 + rnd.uniform(-0.06, 0.06)
        bev.append({"event": "step", "phase": "text", "step": s * 40, "max_steps": 1600, "loss": round(loss, 4),
                    "ce": round(loss - 0.35, 4), "kl": round(0.5 + rnd.uniform(0, 0.1), 4),
                    "tok_s": 2010 + rnd.randint(-40, 40), "vram_gb": 4.31, "eta_s": 0})
    bev += [{"event": "saved", "note": "final"}, {"event": "phase", "phase": "exporting GGUF"}, {"event": "done"}]
    _metrics(bd, bev)
    (bd / "log.txt").write_text("Kept layers 0-3 and 20-23 of 24 (block influence).\nTraining finished.\n"
                                "GGUF written: pump-mini-Q8_0.gguf\n", encoding="utf-8")
    (bout / "model" / "config.json").write_text(json.dumps({"model_type": "qwen3_5", "num_hidden_layers": 8}),
                                                encoding="utf-8")
    _sparse(bout / "model" / "model.safetensors", 840_000_000)
    _sparse(bgguf, 446_000_000)


def seed_dataprep(home: Path, train_job: str, t0: float) -> Path:
    """A finished Flintbox Data Prep folder (QLoRA: cleaned text and chat examples), its saved setup and its run."""
    from flintbox import dataprep, train
    work = home.parent / "work"
    kb = home.parent / "shared" / "Pump station handbook"
    out = work / "training-data" / "pump-station-qa"
    for sub in ("text", "chat", "raw"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    spec = {"name": "Pump station QA", "type": "qlora", "out_dir": str(out),
            "sources": {"files": [str(kb)], "urls": [{"url": "https://docs.example-plc.com/manual/", "depth": -1,
                                                       "max_pages": 200}]},
            "quality": {"rules": True, "dedupe": True, "min_chars": 200, "llm": "all"},
            "chat": {"pairs": 3, "style": "balanced", "system": SYSTEM, "eval_share": 0.1, "max_pieces": 0}}
    # a second setup, not prepared yet: the screenshots prepare it with the scripted model
    dataprep.save_project({"name": "Pump station preferences", "type": "dpo",
                           "out_dir": str(work / "training-data" / "pump-station-pref"),
                           "sources": {"files": [str(kb)]},
                           "quality": {"rules": True, "dedupe": True, "min_chars": 200, "llm": "all"},
                           "chat": {"pairs": 4, "style": "short", "system": SYSTEM, "eval_share": 0.25, "max_pieces": 0}})
    spec = dataprep.save_project(spec)
    local = [{"text": t, "source": "local", "title": n.rsplit(".", 1)[0], "path": str(kb / n)} for n, t in HANDBOOK.items()]
    web = [{"text": t, "source": "web", "title": ti, "url": u} for u, ti, t in WEB_PAGES]
    for name, rows in (("text/local.jsonl", local), ("text/web.jsonl", web)):
        (out / name).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    (out / "raw" / "web.jsonl").write_text("".join(json.dumps({"url": r["url"], "title": r["title"], "text": r["text"]})
                                                   + "\n" for r in web), encoding="utf-8")
    # the examples: every question four ways (as a model writes several questions per piece), two kept for evaluation
    variants = ["{q}", "Quick question: {q}", "{q} Please answer briefly.", "For the North reservoir station: {q}"]
    train_rows, eval_rows = [], []
    for i, (q, a, _) in enumerate(QA):
        for k, v in enumerate(variants):
            row = {"messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": v.format(q=q)},
                                {"role": "assistant", "content": a}],
                   "meta": {"source": "local", "title": list(HANDBOOK)[i % len(HANDBOOK)].rsplit(".", 1)[0]}}
            (eval_rows if k == 3 and i % 3 == 0 else train_rows).append(row)
    for name, rows in (("chat/train.jsonl", train_rows), ("chat/eval.jsonl", eval_rows)):
        (out / name).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    chars_l, chars_w = sum(len(r["text"]) for r in local), sum(len(r["text"]) for r in web)
    man = {"format": dataprep.FORMAT, "version": dataprep.VERSION, "name": spec["name"], "created": t0 - 3600,
           "complete": True, "training_type": "qlora", "data_format": "chat", "suits": dataprep.SUITS["chat"],
           "signature": dataprep.signature(spec), "spec": {k: spec[k] for k in ("sources", "quality", "chat")},
           "sources": {"local": {"docs": len(local), "chars": chars_l, "read": len(local)},
                       "web": {"docs": len(web), "chars": chars_w, "pages": 5, "sites": ["https://docs.example-plc.com/manual/"]}},
           "dropped": {"menu-like": 1, "short": 1, "example: not in the source": 3, "example: refers to the excerpt": 2,
                       "duplicate question": 2},
           "counts": {"text_docs": len(local) + len(web), "chat_train": len(train_rows), "chat_eval": len(eval_rows),
                      "pref_train": 0, "pref_eval": 0, "pieces": 11, "conversations": 0},
           "files": {"text": ["text/local.jsonl", "text/web.jsonl"], "chat": {"train": "chat/train.jsonl", "eval": "chat/eval.jsonl"}},
           "model": "qwen3-8b-instruct",
           "llm": {"pieces": 9, "cached": 0, "none": 0, "fallback": 0, "chars_in": chars_l + chars_w, "chars_out": chars_l + chars_w,
                   "secs": 412.0, "calls": 27, "errors": 0},
           "chars": chars_l + chars_w, "tokens_est": (chars_l + chars_w) // 4, "docs": len(local) + len(web)}
    (out / dataprep.MANIFEST).write_text(json.dumps(man, indent=2, ensure_ascii=False), encoding="utf-8")
    dataprep.register(out, man)

    did = "c9d8e7f6a5"
    jd = train.JOBS / did
    jd.mkdir(parents=True)
    (jd / "job.json").write_text(json.dumps({"id": did, "kind": "dataprep", "status": "done", "started": t0 - 4100,
                                             "ended": t0 - 3600, "cfg": {"name": spec["name"], "base_model": "QLoRA",
                                                                         "out_dir": str(out), "type": "qlora"}}, indent=2),
                                 encoding="utf-8")
    _metrics(jd, [{"event": "phase", "phase": "checking the language model"},
                  {"event": "phase", "phase": "cleaning 6 local documents"},
                  {"event": "prep", "stage": "local", "done": 6, "total": 6, "docs": 6, "chars": chars_l},
                  {"event": "phase", "phase": "crawling https://docs.example-plc.com/manual/"},
                  {"event": "phase", "phase": "writing examples from 11 pieces of text"},
                  {"event": "prep", "stage": "examples", "done": 11, "total": 11, "examples": len(QA) * 4, "pairs": 0}])
    (jd / "log.txt").write_text(
        "language model: qwen3-8b-instruct – cleaning all text – writing chat examples (question and answer)\n"
        "crawling https://docs.example-plc.com/manual/ (depth unlimited, at most 200 pages)\n"
        "https://docs.example-plc.com/manual/: 5 pages\n"
        f"prepared {len(local) + len(web)} documents, {chars_l + chars_w:,} characters in {out}\n"
        f"chat examples: {len(train_rows)} train, {len(eval_rows)} eval\n"
        "removed: duplicate question 2, example: not in the source 3, example: refers to the excerpt 2, menu-like 1, short 1\n",
        encoding="utf-8")
    return out


def _remove(root: Path):
    """Delete the demo folder. The training environment inside it is a link to the real one: unlink it first."""
    env = root / "home" / "train-env"
    if env.is_junction() or env.is_symlink():
        os.rmdir(env) if env.is_junction() else env.unlink()
    shutil.rmtree(root)


def build(root: Path, mock_port: int) -> dict:
    root = root.resolve()
    if root.exists():
        _remove(root)
    home, work, kb = root / "home", root / "work" / "pump-monitor", root / "shared" / "Pump station handbook"
    for base, files in ((work, PROJECT), (kb, HANDBOOK), (root / "shared" / "Station operations", OPERATIONS)):
        for rel, text in files.items():
            f = base / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text, encoding="utf-8")
    home.mkdir(parents=True)
    url = f"http://127.0.0.1:{mock_port}/v1"
    cfg = {
        "providers": [
            {"id": "local", "name": "llama.cpp on this PC", "base_url": url, "api_key": "",
             "models": ["qwen3-8b-instruct", "bge-m3"], "context_length": 32768},
            {"id": "workstation", "name": "Workstation (LAN)", "base_url": "http://192.168.1.40:8080/v1", "api_key": "",
             "models": ["qwen3-coder-30b-a3b"], "context_length": 65536},
        ],
        "active": {"provider": "local", "model": "qwen3-8b-instruct"},
        "permission_mode": "ask",
        "default_workspace": str(work),
        "skill_dirs": [],
        "mcpServers": {
            "github": {"type": "http", "url": "https://api.githubcopilot.com/mcp/",
                       "headers": {"Authorization": "Bearer ${GITHUB_TOKEN}",
                                   "X-MCP-Toolsets": "repos,issues,pull_requests,actions,users"},
                       "enabled": False, "builtin": True,
                       "description": "GitHub (official remote MCP). Set GITHUB_TOKEN in Settings > Secrets."},
            "filesystem": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", str(work)],
                           "enabled": False, "description": "Files of the pump-monitor project"},
        },
    }
    (home / "config.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    (home / "memory").mkdir()
    (home / "memory" / "USER.md").write_text(
        "Works on the pump-monitor service for a water utility\n§\nPrefers metric units (m3/h, bar)\n§\n"
        "Wants tests with every code change", encoding="utf-8")
    (home / "memory" / "MEMORY.md").write_text(
        "pump-monitor: run tests with `uv run pytest`\n§\nstation.toml holds the alarm limits", encoding="utf-8")
    sk = home / "skills" / "release-checklist"
    sk.mkdir(parents=True)
    (sk / "SKILL.md").write_text("---\nname: release-checklist\ndescription: Steps before tagging a pump-monitor "
                                 "release\n---\n\n1. Run `uv run pytest`.\n2. Bump the version in pyproject.toml.\n"
                                 "3. Add the changes to CHANGELOG.md.\n4. Tag `v<version>` and push.\n",
                                 encoding="utf-8")
    real_env = Path.home() / ".flintbox" / "train-env"
    if real_env.is_dir():  # show an installed training environment (read only: nothing is trained in the demo)
        subprocess.run(["cmd", "/c", "mklink", "/J", str(home / "train-env"), str(real_env)], check=True,
                       capture_output=True)
    seed_training(home)
    return {"root": str(root), "home": str(home), "work": str(work), "kb": str(kb)}


if __name__ == "__main__":
    print(json.dumps(build(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 7990)))
