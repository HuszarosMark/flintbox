"""Rule-based text quality for training data. Standard library only: imported both by the app (data preparation) and
by the scripts that run in the training environment (Hugging Face streams).

What it does to one document (`clean`):
  - Unicode NFC, no control characters, one space between words, at most one empty line between paragraphs
  - words broken across lines ("infor-\\nmation") are joined again
  - short lines that are typical page furniture (cookie notices, "share", "log in", "all rights reserved", ...) go
and what makes a document drop out (`quality`):
  - too short, too few letters (tables of numbers, code dumps, mojibake), mostly repeated lines,
    mostly menu-like short lines, replacement characters (broken encoding)
Across documents:
  - `Boilerplate`: lines that appear on many pages of the same site (menus, footers) are removed
  - `Dedupe`: exact (normalised) duplicate documents and repeated long paragraphs are removed
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter, defaultdict

_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b\u200e\u200f\ufeff]")
_SPACES = re.compile(r"[ \t\u00a0\u2000-\u200a\u202f\u205f\u3000]+")
_HYPHEN = re.compile(r"(\w)-\n(\w)")
_BLANKS = re.compile(r"\n{3,}")
_WORD = re.compile(r"\w+", re.U)

# short lines that are page furniture, in the languages Flintbox users write most (English, Hungarian, German)
_FURNITURE = re.compile(r"""(?ix)^\W*(
    cookie|cookies|accept\ all|elfogad|süti|sütik|adatvédelm|privacy\ policy|terms\ of\ (use|service)|
    all\ rights\ reserved|minden\ jog\ fenntartva|copyright|©|
    share|megosztás|oszd\ meg|tweet|like\ us|follow\ us|kövess|
    log\ ?in|sign\ ?in|sign\ up|register|bejelentkezés|regisztráció|kijelentkezés|anmelden|
    subscribe|newsletter|hírlevél|feliratkozás|
    read\ more|tovább|bővebben|olvass\ tovább|weiterlesen|
    skip\ to\ (main\ )?content|ugrás\ a\ tartalomhoz|back\ to\ top|vissza\ a\ tetejére|
    previous|next|előző|következő|home|kezdőlap|főoldal|menu|menü|search|keresés|
    advertisement|hirdetés|reklám|sponsored|szponzorált|
    comments?|hozzászólás|kommentek?|leave\ a\ reply|
    print|nyomtatás|e-?mail\ this|
    loading|betöltés
    )\b""")

# these begin ordinary sentences and headings too ("Print the form and sign it."): only alone, in a menu, or with the usual word after them
_ALSO_TEXT = re.compile(r"""(?ix)^\W*(share|register|previous|next|home|menu|search|comments?|print|loading|advertisement|tweet|
    előző|következő|tovább|bővebben|keresés|nyomtatás|megosztás|regisztráció|betöltés|hirdetés|reklám|hozzászólás)\b""")
_USUAL = re.compile(r"(?i)^\W*\w+\W+(on|via|this|page|post|article|results?|with|oldal|bejegyzés|cikk)\b")

DEFAULTS = {"min_chars": 200, "min_words": 30, "min_letters": 0.6, "max_dup_lines": 0.3, "max_short_lines": 0.6}


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFC", text or "").replace("\r\n", "\n").replace("\r", "\n")
    t = _CTRL.sub("", t)
    t = _HYPHEN.sub(r"\1\2", t)
    lines = [_SPACES.sub(" ", ln).strip() for ln in t.split("\n")]
    return _BLANKS.sub("\n\n", "\n".join(lines)).strip()


_WRAP = re.compile(r"([^\n]{40,}[^\n.!?:;\"'»”)\]])\n(?=[a-záéíóöőúüű(])")


def unwrap(text: str) -> str:
    """Join lines that were hard-wrapped in the middle of a sentence (a long line without an ending, then a line that
    starts in lower case). Lists, headings and short lines stay as they are."""
    return _WRAP.sub(r"\1 ", text)


def strip_furniture(text: str) -> str:
    # only short lines of a few words: "Home schooling is popular in…" stays, "Home | News | Contact" goes
    def furniture(ln: str) -> bool:
        n = len(_WORD.findall(ln)) if len(ln) < 70 else 99
        return n <= 6 and bool(_FURNITURE.match(ln)) and (
            n <= 2 or not _ALSO_TEXT.match(ln) or bool(re.search(r"[|•·»›]", ln)) or bool(_USUAL.match(ln)) and ln[-1:] not in ".!?")
    return "\n".join(ln for ln in text.split("\n") if not furniture(ln))


def quality(text: str, opts: dict | None = None) -> str:
    """'' when the document is good enough, otherwise the reason it is not."""
    o = {**DEFAULTS, **(opts or {})}
    if len(text) < o["min_chars"]:
        return "short"
    words = _WORD.findall(text)
    if len(words) < o["min_words"]:
        return "short"
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return "short"
    if sum(c.isalpha() for c in chars) / len(chars) < o["min_letters"]:
        return "few letters"
    if text.count("\ufffd") > max(3, len(text) // 500):
        return "broken encoding"
    lines = [ln for ln in text.split("\n") if ln.strip()]
    if len(lines) >= 5:
        c = Counter(lines)
        if sum(n for n in c.values() if n > 1) / len(lines) > o["max_dup_lines"]:
            return "repeated lines"
        if sum(1 for ln in lines if len(ln) < 30) / len(lines) > o["max_short_lines"] and len(text) / len(lines) < 40:
            return "menu-like"
    return ""


def clean(text: str, opts: dict | None = None) -> tuple[str, str]:
    """(cleaned text, reason it was dropped or '')."""
    t = unwrap(strip_furniture(normalize(text)))
    t = _BLANKS.sub("\n\n", t).strip()
    return t, quality(t, opts)


def _key(s: str) -> bytes:
    return hashlib.blake2b(" ".join(_WORD.findall(s.lower())).encode("utf-8"), digest_size=8).digest()


class Dedupe:
    """Exact duplicates (ignoring case, spaces and punctuation), and long paragraphs seen before."""

    def __init__(self, paragraphs: bool = True):
        self.docs: set[bytes] = set()
        self.paras: set[bytes] = set()
        self.paragraphs = paragraphs

    def __call__(self, text: str) -> str:
        """The text without what was already seen ('' if nothing new is left)."""
        k = _key(text)
        if k in self.docs:
            return ""
        self.docs.add(k)
        if not self.paragraphs:
            return text
        out = []
        for p in text.split("\n\n"):
            if len(p) >= 120:
                pk = _key(p)
                if pk in self.paras:
                    continue
                self.paras.add(pk)
            out.append(p)
        return "\n\n".join(out)


class Boilerplate:
    """Lines repeated on many pages of the same site (menus, footers, sidebars). Feed all pages with `add`, then `strip`."""

    def __init__(self, min_pages: int = 3, share: float = 0.3):
        self.count: dict[str, Counter] = defaultdict(Counter)
        self.pages: Counter = Counter()
        self.min_pages, self.share = min_pages, share

    def add(self, site: str, text: str):
        self.pages[site] += 1
        self.count[site].update({ln.strip() for ln in text.split("\n") if 0 < len(ln.strip()) < 200})

    def strip(self, site: str, text: str) -> str:
        n = self.pages[site]
        if n < self.min_pages:
            return text
        lim = max(self.min_pages, self.share * n)
        c = self.count[site]
        return _BLANKS.sub("\n\n", "\n".join(ln for ln in text.split("\n") if c.get(ln.strip(), 0) < lim)).strip()


def est_tokens(chars: int) -> int:
    """Rough token count of text for a ~16-250k vocabulary (about 4 characters per token)."""
    return int(chars / 4)
