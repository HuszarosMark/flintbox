"""Incognito conversations: kept in this process's memory only, gone when they are ended or Flintbox is closed.

Where a conversation would otherwise leave traces, and what happens instead:

- database (messages, search index, titles, file versions for rewind): store.py keeps them in a database in memory
- audit log: no entries (audit.py); where an organization requires the log, there are no incognito conversations
- program log: nothing that is logged while an incognito request runs is written (quiet_logs)
- memory and skills: the tools that write them are not offered
- MCP servers: not offered, they are other programs with records of their own
- attachments: read in memory instead of being copied into the working folder
- output of background commands: kept in memory instead of a log file
- the page: answers of the API are marked "no-store", and the page does not remember the conversation
- the model: engine settings that write prompts to the disk are refused (blocked), and an engine of Flintbox that has read the
  conversation is stopped afterwards, because it keeps the text in its cache

Not covered, and said so in the window: files and commands the agent was asked for, websites it visits, a model that runs
in another program or on another computer, and Windows moving memory to its page file.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from contextvars import ContextVar
from pathlib import Path
from urllib.parse import urlparse

from . import policy, store

TOOLS_OFF = {"memory", "skill_manage"}
FILES = "incognito:/"  # how the model names an attachment that exists only in memory
PROMPT = ("# Incognito conversation\nNothing of this conversation is kept after it ends. Do not write anything from it into "
          "files, and do not pass it on, unless the user asks for exactly that. Memory, skills and MCP tools are switched off. "
          f"Attachments named {FILES}… exist only in memory: read them with read_file.")
running: ContextVar[bool] = ContextVar("flintbox_incognito", default=False)
_used: dict[str, set[str]] = {}  # conversation -> engine models that have read it

# settings with which a model server writes what it is asked to the disk
_FLAGS = re.compile(r"(?:^|\s)(--(?:cache-disk|log-file|log-prompts-dir|slot-save-path|log-verbose|verbose|lookup-cache-dynamic|"
                    r"conversation-cache-disk-dir|conversation-cache-dir|pin-dir|cache-dir|shared-prefix-dir|trace-events)|-v|-lcd|(?:-lv|--(?:log-)?verbosity)[\s=]+(?:[4-9]|\d\d))(?=[\s=]|$)")
_KEYS = ("conversation_cache_disk_dir", "conversation_cache_dir", "slot_save_path", "pin_dir", "cache_dir", "shared_prefix_dir",
         "warm_start")
_ENV = ("STRATA_POLY_CONV_DISK_DIR", "LLAMA_LOG_FILE", "LLAMA_ARG_LOG_FILE", "LLAMA_ARG_CACHE_DISK", "LLAMA_ARG_SLOT_SAVE_PATH",
        "LLAMA_ARG_LOG_PROMPTS_DIR")


def allowed() -> bool:
    return policy.incognito_allowed()


# ------------------------------------------------------------------ the model
def blocked(provider: dict, images: bool = False) -> str:
    """Why this model must not get an incognito conversation ("" when it may): its server would write it to the disk."""
    eid = provider.get("engine")
    if not eid:
        return ""
    from . import engine
    m = engine.get(eid) or {}
    found = _FLAGS.findall(" " + str(m.get("extra") or ""))
    if engine.is_poly(m):
        try:
            c = json.loads(Path(m["strata"]).read_text(encoding="utf-8"))
        except (OSError, ValueError, KeyError):
            c = {}
        found += _FLAGS.findall(" " + " ".join(str(a) for a in c.get("args") or [])) + [k for k in _KEYS if c.get(k)]
        if images:
            return ("Incognito: PolyStrata writes pictures to a temporary file before it reads them, so this message was not "
                    "sent. Leave the picture out, or choose another model.")
    found += [k for k in _ENV if os.environ.get(k)]
    if found:
        return (f"Incognito: this model is set up to write conversations to the disk ({', '.join(sorted(set(found)))}), so nothing "
                "was sent. Remove that in Settings › Models, or choose another model.")
    return ""


def notes(provider: dict) -> list[str]:
    """What Flintbox cannot promise with this model."""
    if provider.get("engine"):
        return []
    host = urlparse(provider.get("base_url") or "").hostname or ""
    if host in ("127.0.0.1", "localhost", "::1"):
        return [f"The model runs in another program ({provider.get('name') or host}). Whether that program keeps a record is up to it."]
    return [f"The model runs on another computer ({host}). It gets the conversation and may keep it."]


def used(sid: str, provider: dict):
    if provider.get("engine"):
        _used.setdefault(sid, set()).add(provider["engine"])


# ------------------------------------------------------------------ the end
async def end(sid: str, task: asyncio.Task | None = None):
    """Forget the conversation: its texts, files and commands now, the model's copy as soon as it is not answering others."""
    if task and not task.done():
        task.cancel()
        await asyncio.wait({task}, timeout=5)
    from .tools import shell
    shell.forget(sid)
    store.delete_session(sid)
    engines = _used.pop(sid, set())
    from . import rerank
    await asyncio.to_thread(rerank.stop)
    if engines:
        t = asyncio.create_task(_clear(engines))
        _tasks.add(t)
        t.add_done_callback(_tasks.discard)


_tasks: set[asyncio.Task] = set()


async def _clear(engines: set[str]):
    from . import engine
    for eid in engines:
        for _ in range(300):  # another conversation is being answered: wait for its end, up to ten minutes
            if not await engine._busy(eid):
                break
            await asyncio.sleep(2)
        await asyncio.to_thread(engine.stop, eid)


# ------------------------------------------------------------------ the program log
class _Quiet(logging.Filter):
    def filter(self, record) -> bool:
        return not running.get()


def quiet_logs():
    """Web addresses (with what was searched for) never belong into the log; while an incognito request runs, nothing does."""
    for name in ("httpx", "httpcore", "httpx2", "httpcore2", "urllib3", "primp", "ddgs", "hpack"):
        logging.getLogger(name).setLevel(logging.WARNING)
    for h in logging.getLogger().handlers:
        if not any(isinstance(f, _Quiet) for f in h.filters):
            h.addFilter(_Quiet())
