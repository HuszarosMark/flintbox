"""Notices a model that goes round in circles: the same call with the same result, or the same piece of text, again and again.

Small models do this when they have no further idea. The step limit alone does not help: with a high limit (long CAD
sessions need one) such a turn runs for hours."""
from __future__ import annotations

import hashlib
import json

WARN = 3        # the same call brought the same result this many times: the model is told
STOP = 6        # ... and here the turn ends
STOP_SLOW = 20  # for calls that take long, such as waiting for a download and looking again
SLOW = 8.0      # seconds


def loop(text: str) -> tuple[int, int] | None:
    """(start, length of the piece) when a text ends with the same short piece again and again: "Fiííííí…". At least 20 times and 200
    characters, so that a line of a table or a few equal numbers are none. For answers that did not end by themselves."""
    for n in range(1, 81):
        tail = text[-max(200, 20 * n):]
        if len(tail) >= max(200, 20 * n) and tail[n:] == tail[:-n]:
            start = len(text) - len(tail)
            while start and text[start - 1] == text[start - 1 + n]:
                start -= 1
            return start, n
    return None


def without_loop(text: str) -> str:
    """The text with only the beginning of its loop: a model that reads the whole of it in its next prompt easily goes on with it."""
    found = loop(text)
    return text[:found[0] + max(found[1], 3)].rstrip() + "…" if found else text


def _key(*parts) -> str:
    return hashlib.sha256("\0".join(map(str, parts)).encode("utf-8", "replace")).hexdigest()


class Repeats:
    def __init__(self):
        self.seen: dict[str, tuple[str, int]] = {}  # call -> (its last result, how many times in a row it was that one)

    def note(self, name: str, args, out: str, changed: bool = False, seconds: float = 0.0) -> tuple[str, bool]:
        """(what to tell the model after this result, whether the turn has to end). `changed`: the call may have changed
        something, so other calls that are repeated after it (running the tests after an edit) are no circle."""
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                pass
        call = _key(name, args if isinstance(args, str) else json.dumps(args, sort_keys=True, ensure_ascii=False))
        result = _key(out)
        last, n = self.seen.get(call, ("", 0))
        n = n + 1 if last == result else 1
        if call not in self.seen and changed:
            self.seen.clear()
        self.seen[call] = (result, n)
        if n >= (STOP_SLOW if seconds >= SLOW else STOP):
            return (f"\n\n[Flintbox ended this turn: {name} was called {n} times with the same arguments and brought the same "
                    "result each time. Do not repeat it. Say what is missing, or try something different.]"), True
        if n >= WARN:
            return (f"\n\n[Flintbox: this is the {n}th time that this exact call brought this exact result. Calling it again will not "
                    "help. Try something different, or tell the user what you could not find out. The turn ends if it goes on.]"), False
        return "", False
