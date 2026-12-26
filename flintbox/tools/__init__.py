"""Tool registry. Built-in tools register themselves with @tool; MCP tools are added dynamically."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable


@dataclass
class Tool:
    name: str
    description: str
    params: dict
    fn: Callable[..., Awaitable[Any]]
    risk: str = "read"  # read | write | exec | network | meta | mcp
    toolset: str = "core"
    deferred: bool = False
    manual: str = ""  # the full description, when `description` is a shortened one (mcp_tool_help reads it)
    paid: str = ""  # why a call can cost money: it then asks in every mode, and the answer is not remembered

    def schema(self) -> dict:
        return {"type": "function", "function": {"name": self.name, "description": self.description,
                                                 "parameters": self.params}}


def plain_path(p: str) -> str:
    """The usual spelling of a Windows path: `\\\\?\\C:\\x` and `C:\\x` are the same file, and must be judged alike."""
    s = str(p)
    if re.match(r"[\\/]{2}[?.][\\/]", s):
        rest = s[4:]
        if re.match(r"UNC[\\/]", rest, re.I):
            return "\\\\" + rest[4:]
        if re.match(r"[A-Za-z]:[\\/]", rest):
            return rest
    return s


@dataclass
class ToolContext:
    session_id: str
    workspace: Path
    turn: int
    emit: Callable[[dict], Awaitable[None]]
    agent: Any  # the running Agent
    depth: int = 0
    extra: dict = field(default_factory=dict)

    def resolve(self, p: str) -> Path:
        path = Path(plain_path(p)).expanduser()
        if not path.is_absolute():
            path = self.workspace / path
        return path.resolve()

    def inside(self, p: Path) -> bool:
        try:
            p.resolve().relative_to(self.workspace.resolve())
            return True
        except ValueError:
            return False


class Output(str):
    """A tool result with pictures (data: URLs), for models that can read images."""
    images: list[str]

    def __new__(cls, text: str, images: list[str] | None = None):
        o = super().__new__(cls, text)
        o.images = images or []
        return o


class ToolError(Exception):
    pass


REGISTRY: dict[str, Tool] = {}


def tool(name: str, description: str, params: dict, risk: str = "read", toolset: str = "core"):
    def deco(fn):
        REGISTRY[name] = Tool(name, description, {"type": "object", **params}, fn, risk, toolset)
        return fn
    return deco


def load_builtin():
    from . import fs, shell, web, hermes, orchestration, knowledge  # noqa: F401
