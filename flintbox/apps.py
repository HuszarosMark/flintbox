"""The five Flintbox programs share one code base and one data folder (~/.flintbox); each shows its own part of the UI.

  Flintbox       – agent chat, extensions, model hub, connections
  Flintbox RAG   – knowledge bases: sources, indexing, search, research chat (reasoning + web)
  Flintbox LoRA  – LoRA fine-tuning: base model picker (hub), datasets, training, Ollama export
  Flintbox LLM Builder – design and train small models (inherit / distill / from scratch), size advisor, GGUF for Ollama
  Flintbox Data Prep – web sites, files and datasets -> a training data folder (clean text, chat examples, preference pairs)
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

APPS = {
    "core": {"name": "Flintbox", "exe": "Flintbox.exe", "port": 7860, "views": ["chat", "extensions", "hub"],
             "settings": ["models", "soul", "personas", "secrets", "advanced"]},
    "rag": {"name": "Flintbox RAG", "exe": "Flintbox RAG.exe", "port": 7870, "views": ["chat", "knowledge"],
            "settings": ["models", "secrets"]},
    "lora": {"name": "Flintbox LoRA", "exe": "Flintbox LoRA.exe", "port": 7880, "views": ["training", "mymodels", "evals", "insight", "inspect", "hub"],
             "settings": ["models", "secrets"]},
    "builder": {"name": "Flintbox LLM Builder", "exe": "Flintbox LLM Builder.exe", "port": 7890, "views": ["builder", "mymodels", "inspect"],
                "settings": ["models", "secrets"]},
    "dataprep": {"name": "Flintbox Data Prep", "exe": "Flintbox Data Prep.exe", "port": 7900, "views": ["dataprep"],
                 "settings": ["models", "secrets"]},
}

APP = os.environ.get("FLINTBOX_APP", "core")
if APP not in APPS:
    APP = "core"


def set_app(app: str) -> None:
    global APP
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
    if app not in APPS:
        return False
    exe = exe_path(app)
    cmd = [str(exe)] if exe else ([sys.executable, "-m", "flintbox.desktop", "--app", app]
                                  if not getattr(sys, "frozen", False) else None)
    if not cmd:
        return False
    flags = 0
    if os.name == "nt":  # outlive this app (not killed with our job object), no console
        flags = 0x00000008 | 0x00000200 | 0x01000000  # DETACHED | NEW_PROCESS_GROUP | BREAKAWAY_FROM_JOB
    env = {k: v for k, v in os.environ.items() if k not in ("FLINTBOX_APP", "FLINTBOX_PORT")}
    subprocess.Popen(cmd, creationflags=flags, env=env, close_fds=True)
    return True
