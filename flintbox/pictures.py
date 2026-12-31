"""Pictures in knowledge bases: the text in them, read by Windows (winocr.py), and on request a description by a model that can
see. Both become the text of the document, so a picture is found like any other one.

What was read is kept with the document: another search mode or a rebuild does not send thousands of pictures to the model again."""
from __future__ import annotations

import asyncio
import re
from pathlib import Path

from . import winocr
from .llm import LLM, LLMError

EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff", ".heic", ".heif"}
MODES = ("", "text", "describe")
BATCH = 20        # pictures for one start of the text recognition
AT_ONCE = 2       # descriptions asked for at the same time
WORDS = 450       # tokens for one description
GIVE_UP = 3       # descriptions that failed one after the other: it is the model, not the pictures
LANGUAGE = re.compile(r"[^\W\d_][^\W\d_ ()\-]*(?:[ ()\-]+[^\W\d_]*)*")
PROMPT = ("Describe this picture for a search index in 2 to 4 sentences: what is in it, who or what does what, the place, colours, "
          "striking details. If there is text in the picture, copy the important text exactly. Only what can be seen, no introduction.")
NO_THINK = {"chat_template_kwargs": {"enable_thinking": False}}


def language(name) -> str:
    name = " ".join(str(name or "").split()) or "English"
    if len(name) > 40 or not LANGUAGE.fullmatch(name):
        raise ValueError("Enter the name of a language, for example Hungarian")
    return name


def prompt(lang: str) -> str:
    return PROMPT + ("" if lang == "English" else f" Write the description in {lang}, whatever language the text in the picture has.")


def whole_sentences(text: str) -> str:
    """A description that was cut off, up to the end of its last whole sentence."""
    m = re.match(r".*[.!?…。](?=\s|$)", text, re.S)
    return m[0] if m else text


class Waiting(Exception):
    """The picture cannot be read now, and neither can the others; it stays as it was and is read in a later run."""


class Reader:
    """Reads the pictures of one index run. text() is called for one after the other and reads ahead."""

    def __init__(self, coll: dict):
        self.describe = coll["pictures"] == "describe"
        self.lang = coll["vision_lang"] or "English"
        self.how = "\n".join((coll["pictures"], *((coll["vision_provider"], coll["vision_model"], self.lang) if self.describe else ())))
        self.where = coll["vision_provider"], coll["vision_model"]
        self.got: dict[Path, tuple[str, str] | Exception] = {}
        self.llm: LLM | None = None
        self.stop: Waiting | None = None
        self.bad = 0
        self.again = False  # is it worth trying the same pictures again soon?

    async def text(self, p: Path, following: list[Path], stopped=lambda: False) -> tuple[str, str]:
        """(its text, what is missing from it and why). `following`: the pictures that come next, this one first."""
        if self.stop:
            raise self.stop
        if p not in self.got:
            self.got = {}
            await self._ahead(following[:BATCH], stopped)
        r = self.got.pop(p, None) or self.stop or Waiting("not read")
        if isinstance(r, Exception):
            raise r
        return r

    async def _ahead(self, batch: list[Path], stopped):
        if self.describe and not self.llm:
            await self._connect()
        try:
            read = await asyncio.to_thread(winocr.pictures, batch, self.describe)
        except RuntimeError as e:
            self.stop = Waiting(str(e))
            raise self.stop from None
        gate = asyncio.Semaphore(AT_ONCE)

        async def one(p: Path, r: dict):
            if "error" in r:
                self.got[p] = ValueError(f"this picture cannot be read: {r['error']}")
                return
            text = r["text"].strip() if re.search(r"\w{3}", r["text"]) else ""  # specks in a photo look like single letters
            missing = ""
            if r["jpeg"]:
                async with gate:
                    if self.stop or stopped():
                        return
                    try:
                        about = await self._ask(r["jpeg"])
                        self.bad = 0
                        text = f"{about}\n\n{text}".strip()
                    except LLMError as e:
                        self._failed(str(e))
                        if self.stop:
                            return
                        missing = f"not described ({str(e)[:160]})"
            self.got[p] = text, missing
        await asyncio.gather(*(one(p, r) for p, r in zip(batch, read)))

    async def _connect(self):
        from .config import NoConnection, get_provider, load
        name = self.where[1]
        try:
            self.llm = LLM(get_provider(load(), self.where[0]), name, timeout=300)
            can = await self.llm.vision()
        except (LLMError, NoConnection) as e:
            self.llm, self.again = None, not isinstance(e, NoConnection)
            self.stop = Waiting(f"the model {name} cannot be reached: {str(e)[:200]}")
            raise self.stop from None
        if can is False:
            self.stop = Waiting(f"the model {name} cannot see pictures (a GGUF model needs its mmproj file for that)")
            raise self.stop

    async def _ask(self, jpeg: str) -> str:
        r = await self.llm.complete([{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{jpeg}"}},
            {"type": "text", "text": prompt(self.lang)}]}], temperature=0, max_tokens=WORDS, extra=dict(NO_THINK))
        text = whole_sentences(r["content"]) if r["finish_reason"] == "length" else r["content"]
        if not text:
            raise LLMError("the model gave no description")
        return text

    def _failed(self, why: str):
        self.bad += 1
        lost = why.startswith("Connection to model failed") or bool(re.match(r"HTTP (408|425|429|502|503|504)\b", why))
        if (lost or self.bad >= GIVE_UP) and not self.stop:
            self.again = lost
            self.stop = Waiting(f"the model {self.where[1]} does not describe them: {why[:200]}")
