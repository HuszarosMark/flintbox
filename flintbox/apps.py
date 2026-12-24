"""The five Flintbox programs share one code base and one data folder (~/.flintbox); each shows its own part of the UI.

  Flintbox       – agent chat, extensions, model hub, connections
  Flintbox RAG   – knowledge bases: sources, indexing, search, research chat (reasoning + web)
  Flintbox Data Prep – web sites, files and datasets -> a training data folder (clean text, chat examples, preference pairs)
  Flintbox Model Builder – adapt an existing model (QLoRA, LoRA, DoRA, full, continued pretraining, DPO, ORPO) or build
                   a new one (inherit / distill / from scratch); My models, test bench, insight, model inspector
  Flintbox Serve – runs models for other computers: access keys, limits, waiting line, usage (serve.py); works in the
                   background without its window
Flintbox LoRA and Flintbox LLM Builder (up to 0.15) are merged into Flintbox Model Builder; their --app names still work.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

APPS = {
    "core": {"name": "Flintbox", "exe": "Flintbox.exe", "port": 7860, "views": ["chat", "extensions", "hub"],
             "settings": ["models", "share", "soul", "personas", "secrets", "engine", "advanced"]},
    "rag": {"name": "Flintbox RAG", "exe": "Flintbox RAG.exe", "port": 7870, "views": ["chat", "knowledge", "graph"],
            "settings": ["models", "secrets"]},
    "dataprep": {"name": "Flintbox Data Prep", "exe": "Flintbox Data Prep.exe", "port": 7900, "views": ["dataprep"],
                 "settings": ["models", "secrets"]},
    "modelbuilder": {"name": "Flintbox Model Builder", "exe": "Flintbox Model Builder.exe", "port": 7880,
                     "views": ["start", "training", "builder", "mymodels", "evals", "insight", "inspect"],
                     "settings": ["models", "engine", "secrets"]},
    "serve": {"name": "Flintbox Serve", "exe": "Flintbox Serve.exe", "port": 7890, "views": ["server", "offered", "keys", "usage", "network", "hub"],
              "settings": ["models", "engine", "secrets"]},
}
ALIASES = {"lora": "modelbuilder", "builder": "modelbuilder"}  # the programs Flintbox Model Builder replaced

APP = ALIASES.get(os.environ.get("FLINTBOX_APP", "core"), os.environ.get("FLINTBOX_APP", "core"))
if APP not in APPS:
    APP = "core"


def set_app(app: str) -> None:
    global APP
    app = ALIASES.get(app, app)
    APP = app if app in APPS else "core"
    os.environ["FLINTBOX_APP"] = APP


def info() -> dict:
    return {"app": APP, **APPS[APP], "siblings": {k: bool(exe_path(k)) or not getattr(sys, "frozen", False) for k in APPS if k != APP}}


def exe_path(app: str) -> Path | None:
    """Installed sibling program (next to this exe in a frozen build)."""
    if not getattr(sys, "frozen", False):
        return None
    p = Path(sys.executable).with_name(APPS[app]["exe"])
    return p if p.exists() else None


def launch(app: str) -> bool:
    """Start a sibling program. Frozen: its exe; from source: python -m flintbox.desktop --app X."""
    app = ALIASES.get(app, app)
    if app not in APPS:
        return False
    exe = exe_path(app)
    cmd = [str(exe)] if exe else ([sys.executable, "-m", "flintbox.desktop", "--app", app]
                                  if not getattr(sys, "frozen", False) else None)
    if not cmd:
        return False
    start_detached(cmd, {k: v for k, v in os.environ.items() if k not in ("FLINTBOX_APP", "FLINTBOX_PORT")})
    return True


def start_detached(cmd: list[str], env: dict | None = None) -> None:
    """Start a program that outlives this one (it is not killed with our job object), without a console."""
    if os.name != "nt":
        subprocess.Popen(cmd, env=env, close_fds=True)
        return
    flags = 0x00000008 | 0x00000200  # DETACHED | NEW_PROCESS_GROUP
    try:
        subprocess.Popen(cmd, creationflags=flags | 0x01000000, env=env, close_fds=True)  # BREAKAWAY_FROM_JOB
    except PermissionError:  # started from something whose job object lets nobody leave (some remote and management tools)
        subprocess.Popen(cmd, creationflags=flags, env=env, close_fds=True)
