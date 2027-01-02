"""Does an answer from the knowledge bases or the web say what its sources say?

`check()` compares an answer with the excerpts it was written from, without a model and in milliseconds: every [n] must be an
excerpt the model was given, and the figures and identifiers of a statement must stand in the excerpts it cites (or, without a
citation, in any of them). It finds wrong numbers and wrong sources, not a wrong sense in the right words. `ask()` and `read()`
are for that: the model that answered looks at its statements once more."""
from __future__ import annotations

import re
from urllib.parse import unquote

_CITE = re.compile(r"\[(\d{1,3}(?:\s*[,;–-]\s*\d{1,3})*)\](?!\()")
# with the name of the source behind the number: [1 — pump 17.md], [1: Dry-run protection], [1, manual.pdf]
_NAMED = re.compile(r"\[(\d{1,3}(?:\s*[,;–-]\s*\d{1,3})*)(?:(?:\s*—\s*|\s+[–-]\s+|:\s+)(?=[^\W\d]|[^\[\]\n]*\.[a-zA-Z]\w{1,4}\b)[^\[\]\n]{1,200}"
                    r"|\s*[,;]\s*[^\[\]\n]{1,200}\.[a-zA-Z]\w{1,4}\b[^\[\]\n]{0,40})\](?!\()")
_BLOCK = re.compile(r"(?:^|\n\n---\n\n)\[(\d{1,3})\] (?=[^\n]* \([^\n]*part \d)")
_NUMBER = re.compile(r"(?<![\w.,])\d+(?:[.,]\d+|[ \xa0\u202f]\d{3}(?!\d))*(?![\w]*\d)")
_IDENT = re.compile(r"\b(?=[\w-]*\d)(?=[\w-]*[^\W\d_])[^\W_]+(?:-[^\W_]+)*", re.U)
_UNITS = {1: "egy|első|one|first", 2: "két|kett|másod|two|second", 3: "három|harm|three|third", 4: "négy|negy|four", 5: "öt|five|fifth", 6: "hat|six",
          7: "hét|hete|seven", 8: "nyolc|eight", 9: "kilenc|nine|ninth", 10: "tíz|tize|ten", 11: "tizenegy|eleven", 12: "tizenk[eé]t|twelve|twelfth",
          13: "tizenh[aá]r|thirteen", 14: "tizenn[eé]gy|fourteen", 15: "tizenöt|fifteen", 16: "tizenhat|sixteen", 17: "tizenh[eé]t|seventeen",
          18: "tizennyolc|eighteen", 19: "tizenkilenc|nineteen", 20: "húsz|husz|twent", 30: "harminc|thirt", 40: "negyven|fort(?:y|ie)",
          50: "ötven|fift", 60: "hatvan|sixt(?:y|ie)", 70: "hetven|sevent(?:y|ie)", 80: "nyolcvan|eight(?:y|ie)", 90: "kilencven|ninet(?:y|ie)",
          100: "száz|hundred", 1000: "ezer|ezre|thousand"}
_URL = re.compile(r"https?://(?:[^\s()<>\[\]\"'`|]|\([^\s()<>]*\))+", re.I)
LEAST = 3  # 0 to 2 are mostly counting ("two rules"), not facts
MOST = 12  # statements shown, or given to the model


def _word(n: int) -> str:
    """A pattern for a number written as a word, Hungarian or English; "" when there is none."""
    if n in _UNITS:
        return _UNITS[n]
    if 20 < n < 100:
        ten, one = _UNITS[n // 10 * 10], _UNITS[n % 10]
        if n // 10 == 2:
            ten += "|huszon"
        return rf"(?:{ten})(?:y[- ]?)?(?:{one})"
    return ""


def _values(token: str) -> set[str]:
    """What a written number may mean: "1.500" is one and a half in English and fifteen hundred in Hungarian."""
    t = re.sub(r"[  \u202f]", "", token)
    out = {re.sub(r"[.,]", "", t)} if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", t) else set()
    if t.count(".") + t.count(",") <= 1:
        out.add(f"{float(t.replace(',', '.')):g}" if re.search(r"[.,]", t) else str(int(t)))
    return out or {t}


def _numbers(text: str) -> set[str]:
    out = set()
    for m in _NUMBER.findall(text):
        out |= _values(m)
        if " " in m or "\xa0" in m:  # two numbers beside each other, or one with a space for thousands
            for part in re.split(r"[  \u202f]", m):
                out |= _values(part)
    return out


def _idents(text: str) -> set[str]:
    return {_stem(x) for x in _IDENT.findall(text) if re.match(r"[^\W\d]", x)}


def _stem(name: str) -> str:
    """"KX-20-tól", "E21-es": without the Hungarian ending."""
    return re.sub(r"(?<=\d)(?:-[a-záéíóöőúüű]+)+$", "", name).lower()


def _plain(text: str) -> str:
    return re.sub(r"[*_`~]|[‐-―−]", lambda m: "-" if m.group() >= "‐" else "", text)


def excerpts(*texts: str) -> dict[int, str]:
    """{n: excerpt} from what rag.format_hits() wrote. The same number twice: both, one after the other."""
    out: dict[int, str] = {}
    for text in texts:
        found = list(_BLOCK.finditer(text or ""))
        for m, after in zip(found, [*found[1:], None]):
            body = text[m.end():after.start() if after else len(text)]
            out[int(m[1])] = (out[int(m[1])] + "\n" + body) if int(m[1]) in out else body
    return out


def cited(text: str) -> list[int]:
    out: list[int] = []
    for group in _CITE.findall(text):
        for part in re.split(r"[,;]", group):
            ends = [int(x) for x in re.split(r"[–-]", part)]
            out += range(ends[0], min(ends[-1], ends[0] + 30) + 1) if len(ends) > 1 else ends
    return list(dict.fromkeys(out))


def statements(answer: str) -> list[dict]:
    """[{text, cites}]: the sentences, list items and table rows of an answer. Code is left out."""
    out: list[dict] = []
    for line in re.sub(r"```.*?(?:```|$)", "", answer, flags=re.S).splitlines():
        line = _NAMED.sub(r"[\1]", line.strip())
        if not line or re.fullmatch(r"[|:\s-]+", line) or line.startswith("#"):
            continue
        line = re.sub(r"^(?:[-*•>]|\d{1,2}[.)])\s+", "", line)
        pieces = [line] if line.startswith("|") else re.split(r"(?<=[.!?:])\s+(?=[\[*„\"“]*[^\W\d_a-záéíóöőúüű]|\[\d)", line)
        for p in pieces:
            bare = re.sub(r"[\s.,;()*_|]", "", _CITE.sub("", p))
            if not bare and out:  # "… the third day. [2]": the citation behind the full stop
                out[-1]["cites"] += [n for n in cited(p) if n not in out[-1]["cites"]]
            elif bare:
                out.append({"text": p, "cites": cited(p)})
    return out


def _difference(found: list[tuple[str, bool]], i: int) -> bool:
    """Is a figure the difference of the two beside it ("53 vs. 50, +3")? It stands in no source, and is right all the same: the two
    are compared themselves. Only neighbours, and no "3 %" from two litres: else a wrong figure would often fit by chance."""
    values = {float(v) for v in _values(found[i][0]) if re.fullmatch(r"[\d.]+", v) and v.count(".") < 2}
    for a, b in ((i - 2, i - 1), (i - 1, i + 1), (i + 1, i + 2)):
        if a < 0 or b >= len(found) or found[i][1] != found[a][1] and found[i][1] != found[b][1]:
            continue
        x, y = ([float(v) for v in _values(found[k][0]) if re.fullmatch(r"[\d.]+", v) and v.count(".") < 2] for k in (a, b))
        if any(abs(abs(p - q) - v) < 1e-6 for p in x for q in y for v in values):
            return True
    return False


def _missing(text: str, source: str) -> list[str]:
    """Figures and identifiers of a statement that its source does not have."""
    text = re.sub(r"\b(\d{4})[.-]\s?\d{1,2}[.-]\s?\d{1,2}\b\.?", r"\1", text)  # of a date the year: "2021.01.23" may be "23 January 2021" there
    text = re.sub(r"(?<=[^\W\d])-(?=\d+(?:[.,]\d+)?\s?%)", " ", text)  # "EU-27%" is no name
    text, source = _plain(_URL.sub("", _CITE.sub("", text))), _plain(source)
    bare = lambda t: _IDENT.sub(lambda m: " " if re.match(r"[^\W\d]", m.group()) else m.group(), t)  # noqa: E731 - the 40 of a KX-40 is no figure
    have, names, low = _numbers(bare(source)), _idents(source), source.lower()
    out = []
    for x in _IDENT.findall(text):
        if re.match(r"[^\W\d]", x) and (n := _stem(x)) not in names and not any(h.startswith(n + "-") or n.startswith(h + "-") for h in names):
            out.append(x)
    found = [(m.group(), m.string[m.end():].lstrip(" \xa0\u202f").startswith("%")) for m in _NUMBER.finditer(bare(text))]
    for i, (m, _) in enumerate(found):
        values = _values(m)
        if values & have or _difference(found, i) or all(re.fullmatch(r"\d+", v) and int(v) < LEAST for v in values):
            continue
        if any(re.fullmatch(r"\d+", v) and (w := _word(int(v))) and re.search(rf"\b(?:{w})", low) for v in values):
            continue
        out.append(m.strip())
    return list(dict.fromkeys(out))


def check(answer: str, sources: dict[int, str], question: str = "") -> list[dict]:
    """What does not fit, as [{text, kind, what, where}]. kind: "source" (there is no such excerpt), "elsewhere" (the figures are in
    other excerpts than the cited ones: `where`), "figure" (in none of them)."""
    out = []
    whole = "\n".join(sources.values()) + "\n" + question
    for s in statements(answer):
        if gone := [n for n in s["cites"] if n not in sources]:
            out.append({"text": s["text"], "kind": "source", "what": [f"[{n}]" for n in gone], "where": []})
            continue
        if re.search(r"\d\s*[×x*/÷+=≈]\s*\d|=\s*\d", s["text"]):  # a calculation: its result stands nowhere
            continue
        if none := _missing(s["text"], whole):
            out.append({"text": s["text"], "kind": "figure", "what": none, "where": []})
        elif s["cites"] and (off := _missing(s["text"], "\n".join(sources[n] for n in s["cites"]) + "\n" + question)):
            where = [n for n, t in sources.items() if not _missing(" ; ".join(off), t)]
            out.append({"text": s["text"], "kind": "elsewhere", "what": off, "where": where[:3]})
    return out[:MOST]


def _address(url: str) -> str:
    """An address without what does not change the page."""
    return re.sub(r"^https?://(?:www\.)?", "", unquote(url).split("#")[0].rstrip(".,;:!?*_ "), flags=re.I).rstrip("/").replace("/?", "?").lower()


def addresses(answer: str, seen: str) -> list[dict]:
    """Web addresses in an answer that stand in no search result, page or message (`seen`): the model knows them from memory or made
    them up. The front page of a site that was seen is no claim about a page."""
    known = {_address(u) for u in _URL.findall(seen)}
    hosts = {u.split("/")[0] for u in known}
    out: list[dict] = []
    for s in statements(answer):
        gone = [u.rstrip(".,;:!?*_") for u in _URL.findall(s["text"]) if (a := _address(u)) not in known and a not in hosts]
        if gone:
            out.append({"text": s["text"], "kind": "address", "what": list(dict.fromkeys(gone)), "where": []})
    return out[:MOST]


def figures(answer: str, pages: str) -> list[dict]:
    """check() for an answer that is from the web only: no numbered excerpts, so [1] means nothing here."""
    return check(_CITE.sub("", _NAMED.sub(r"[\1]", answer)), {}, pages)


def ask(answer: str, web: bool = False) -> tuple[list[dict], str]:
    """(the statements, the message that lets the model compare them with the excerpts). It follows the conversation the answer was
    written in, so that a local model has to read only this message. No statements: nothing to ask."""
    items = [s for s in statements(answer) if len(re.sub(r"[\W\d_]", "", _CITE.sub("", s["text"]))) >= 12 and not s["text"].rstrip("* ").endswith(("?", ":"))][:MOST]
    lines = "\n".join(f"{i}. {re.sub(r'[*`]', '', s['text'])[:400]}" for i, s in enumerate(items, 1))
    return items, f"""[Automatic check of your answer. Do not use tools.]
Compare these statements of your answer with the {"web pages and search results" if web else "<knowledge> excerpts and search results"} above, word by word:
{lines}

Reply with one line for each statement and nothing else: its number, one of these words, and for "no" what the excerpt says (at most 12 words, in the language of the answer).
yes - an excerpt says it, or it follows from one
no - an excerpt says something else
missing - a fact about the subject that no excerpt and no web page above says
skip - no fact from the documents: advice, an offer, a heading, or a remark about the search or that the documents do not contain something"""


def read(reply: str, items: list[dict]) -> list[dict]:
    """The statements the model takes back, like check() reports them: kind "other" (an excerpt says something else: `what`) or
    "missing"."""
    out = []
    for m in re.finditer(r"^[^\w\n]*(\d{1,2})[^\w\n]+(yes|no|missing|skip)\b[^\w\n]*(.*)$", reply, re.M | re.I):
        n, word = int(m[1]), m[2].lower()
        if 1 <= n <= len(items) and word in ("no", "missing") and not any(o["n"] == n for o in out):
            out.append({"n": n, "text": items[n - 1]["text"], "kind": "other" if word == "no" else "missing",
                        "what": [m[3].strip()[:200]] if word == "no" and m[3].strip() else [], "where": []})
    return [{k: v for k, v in o.items() if k != "n"} for o in out]
