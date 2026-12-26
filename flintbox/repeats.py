"""Notices an agent that goes round in circles: the same call with the same result, again and again.

Small models do this when they have no further idea. The step limit alone does not help: with a high limit (long CAD
sessions need one) such a turn runs for hours."""
from __future__ import annotations

import hashlib
import json

WARN = 3        # the same call brought the same result this many times: the model is told
STOP = 6        # ... and here the turn ends
STOP_SLOW = 20  # for calls that take long, such as waiting for a download and looking again
SLOW = 8.0      # seconds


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
