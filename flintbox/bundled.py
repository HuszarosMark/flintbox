"""Tools shipped inside the installer, in `<install folder>/tools`:

  uv/            uv + uvx: the training environment, `uvx` MCP servers
  git/           MinGit: plugin and marketplace installs, converter updates
  node/          Node.js: `npx` MCP servers
  rg/            ripgrep: fast `grep` tool
  llama.cpp/     llama-server + llama-quantize (Vulkan + CPU backends): the Flintbox engine when no other llama.cpp exists
  llama.cpp-convert/  convert_hf_to_gguf.py, convert_lora_to_gguf.py, gguf-py, conversion: GGUF export

`setup_path()` puts uv, git, node and rg at the front of PATH at start-up, so the program and every child process
(MCP servers, training jobs, shell commands) use these tested versions. llama.cpp stays off PATH; the Flintbox engine
tries it after a llama.cpp of your own and Ollama's.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def root() -> Path | None:
    """The bundled tools folder: next to the exe in an installed build, or $FLINTBOX_TOOLS (for testing from source)."""
    env = os.environ.get("FLINTBOX_TOOLS")
    if env and Path(env).is_dir():
        return Path(env).resolve()
    if getattr(sys, "frozen", False):
        p = Path(sys.executable).with_name("tools")
        if p.is_dir():
            return p
    return None


def path(name: str) -> Path | None:
    r = root()
    p = r / name if r else None
    return p if p and p.exists() else None


def setup_path() -> list[str]:
    """Prepend the bundled tool folders to PATH (idempotent). llama.cpp is NOT put on PATH: the Flintbox engine looks at it
    last, after a llama.cpp of your own and Ollama's CUDA build."""
    r = root()
    if not r:
        return []
    dirs = [r / "uv", r / "git" / "cmd", r / "node", r / "rg"]
    have = os.environ.get("PATH", "").split(os.pathsep)
    add = [str(d) for d in dirs if d.is_dir() and str(d) not in have]
    if add:
        os.environ["PATH"] = os.pathsep.join(add + have)
    return add


def llama_dir() -> Path | None:
    return path("llama.cpp")


def converter_dir() -> Path | None:
    p = path("llama.cpp-convert")
    return p if p and (p / "convert_hf_to_gguf.py").exists() else None
