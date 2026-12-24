"""Tool registry. Built-in tools register themselves with @tool; MCP tools are added dynamically."""
from __future__ import annotations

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

    def schema(self) -> dict:
        return {"type": "function", "function": {"name": self.name, "description": self.description,
                                                 "parameters": self.params}}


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
        path = Path(p).expanduser()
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
