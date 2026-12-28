"""The knowledge graph of a knowledge base: its terms (phrases, names, part numbers), what appears together, and the topics
they form. Made from the indexed passages with counting only – no model, no network – so it takes seconds and never invents
a connection: a line means that the two terms are in the same passages, and those passages can be shown.
"""
from __future__ import annotations

import math
import re
import threading
from collections import Counter, defaultdict

from . import rag

MAX_CHUNKS = 6000  # of a bigger knowledge base an even sample is read
GROUPS = 8  # topics with a colour of their own; the smaller ones share "Other"
LIMITS = (40, 80, 140)

# words that carry no topic, besides rag.STOP
_COMMON = set("""
kell kellett kellene lehet lehetett lehetne legyen legyenek lenne volna voltak vannak nincs nincsenek csak már még majd minden mindig
mindkét akkor amikor amíg addig után előtt alatt között szerint esetén esetében miatt helyett mellett nélkül közben kívül felett
ha mert mivel illetve valamint vagyis tehát ezért azért így úgy ott itt innen onnan ide oda ezek azok ennek annak ebben abban ezzel azzal
ezen azon erre arra ettől attól egyik másik többi több kevesebb legalább legfeljebb nagyon kicsit teljes egész saját adott azonos külön
kérjük kérje kérni kérjen kérhet tud tudja lehetőség szükséges fontos első második harmadik utolsó következő előző új régi nagy kis jó
napon naponta naptól napja napig nap óra órán órával perc percen percig hét héten hónap hónapban év évben évente darab forint euró
történik végzi végezze készül készít kerül kerülnek veszi vegye adja adjon írja írjon nézze használja használjon használni küldje küldjön
nulla két három négy öt hat hét nyolc kilenc tíz tizenegy tizenkettő tizenkét tizenhárom tizennégy tizenöt tizenhat húsz huszonegy
huszonnégy harminc negyven ötven hatvan hetven nyolcvan kilencven száz kétszáz ezer millió milliárd fél negyed egyetlen egyszer kétszer
maga magát saját amely amelyek amelyet amelyik aki akik akit ami amit ahol ahogy ennél annál ennyi annyi olyan ilyen vissza mellé belül
kívülről újra ismét együtt külön havi heti napi éves évi hetente havonta évente naponta hétköznap hétvégén otthonról érvényes esedékes
használható indul mentjük teendő szól jön megy ad kap marad válik jelent számít tartozik vonatkozik található megtalálható akár illetőleg
hívja hívjon menjen tegye tartja tartson indítsa állítsa nyissa zárja jelentse jelenteni ellenőrizze várjon ismételje cserélje felel dönt
also after all any are because been before being between both but can cannot could did does done down during each either else every few first
for from get give given goes had has have having her here him his how however into its itself just last least less let like made make makes
many may means might more most much must need needs neither never new next none nor not now off often old once one only other others our out
over own per please put said same see seen several shall she should since some still such take takes than that the their them then there
these they this those through thus too two under until upon use used uses using very want was way well were what when where whether which
while who whole whom whose why will with within without would yes yet you your three four five six about above again against always and
adding added good compared finding found measured remains short shown page pages day days hour hours minute minutes week month year time times number example including way keep keeps check
""".split())
_WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")
_TOKEN = re.compile(r"[^\W_]+(?:[-./][^\W_]+)*|[^\w\s'’-]|[–—\n]")
_PLACE_LINE = re.compile(r"^\[[^\]\n]{1,60}\]")
_HU_CASE = ("t ot et at öt ban ben ba be ból ből nak nek ra re ról ről hoz hez höz nál nél tól től val vel ig ért on en ön n kor ként "
            "s os es ös as i val-vel ul ül vá vé").split()
_HU_OWN = "a e ja je ai ei jai jei k ok ek ök ak uk ük juk jük unk ünk aik eik nk ink".split()
_SUFFIX = {x + y for x in ["", *_HU_OWN] for y in ["", *_HU_CASE]} | {"s", "es", "'s"} - {""}
_ABLE = re.compile(r"\w{3}(hat|het)(ó|ő|óak|őek|ják|ik|unk|ünk|nak|nek)?$")  # "engedélyezhető": says something about a term, is none
_LONG = str.maketrans("áé", "ae")
_cache: dict[tuple, dict] = {}
_lock = threading.Lock()


# ------------------------------------------------------------------ words
def _plain(text: str) -> tuple[str, str]:
    """(headings, body) of a passage without Markdown marks, addresses and code."""
    text = re.sub(r"```.*?```|`[^`\n]*`", lambda m: m.group().strip("`") if "\n" not in m.group() else " ", text, flags=re.S)
    text = re.sub(r"\]\([^)\n]*\)", "]", text)  # where a Markdown link leads
    text = re.sub(r"https?://\S+|\S+@\S+", " ", text)
    first, _, rest = text.partition("\n")
    heads, body = [], []
    if _PLACE_LINE.match(first) or " › " in first:
        heads.append(_PLACE_LINE.sub("", first).replace(" › ", " . "))
        text = rest
    for line in text.split("\n"):
        (heads if line.lstrip().startswith("#") else body).append(re.sub(r"[*_#>]+", " ", line))
    return "\n".join(heads), "\n".join(body)


def stems(words: Counter) -> dict[str, str]:
    """word -> the word it is a form of: "kompresszorokhoz" -> "kompresszor", "pumps" -> "pump". Only forms of words that
    occur themselves are joined, so nothing is cut that is not a known word."""
    out = {}
    for w in words:
        best = w
        for cut in range(1, min(9, len(w) - 3)):
            base, end = w[:-cut], w[-cut:]
            if end not in _SUFFIX:
                continue
            # "utcát" is a form of "utca", "szavak" of "szó"
            for b in (base, base[:-1] + base[-1].translate(_LONG), base[:-2] + "ó" if base.endswith("av") else base):
                if b != w and b in words:
                    best = b
            # -val/-vel and -vá/-vé take the last consonant: "szivattyúval", "géppel"
        if len(w) > 5 and w[-3:-2] == w[-4:-3] and w[-2:] in ("al", "el") and w[:-3] in words:
            best = w[:-3]
        out[w] = best
    for w in out:  # a form of a form
        seen = {w}
        while out[out[w]] != out[w] and out[w] not in seen:
            seen.add(out[w])
            out[w] = out[out[w]]
    return out


def terms(chunks: list[tuple[int, int, str]]) -> dict[str, dict]:
    """The terms of (chunk id, document id, text): key -> {"label", "kind", "chunks": {id: times}, "docs", "head", "score"}."""
    words, texts = Counter(), []
    for cid, doc, text in chunks:
        parts = _plain(text)
        texts.append((cid, doc, parts))
        for p in parts:
            words.update(w.lower() for w in _WORD.findall(p))
    base = stems(words)
    boring = lambda k: len(k) < 3 or k in _COMMON or k in rag.STOP or _ABLE.search(k) is not None
    found: dict[str, dict] = {}
    single, pairs = Counter(), Counter()
    seqs = []

    def add(key, shown, kind, cid, doc, head):
        t = found.setdefault(key, {"labels": Counter(), "kind": kind, "chunks": Counter(), "docs": Counter(), "head": 0, "capital": 0})
        t["labels"][shown] += 1
        t["chunks"][cid] += 1
        t["docs"][doc] += 1
        t["head"] += head
        return t

    for cid, doc, parts in texts:
        for head, p in zip((1, 0), parts):
            codes = {c.strip(".-/") for c in rag.CODE.findall(p)}
            codes = {re.sub(r"(?<=\d)-[a-záéíóöőúüű]+$", "", c) for c in codes}
            for c in codes:
                if 2 < len(c) <= 24 and re.search(r"[A-Za-zÁ-ű]", c) and re.search(r"\d", c) and not re.fullmatch(r"\d+[a-zA-Z%°]{1,3}", c):
                    add(c.upper(), c, "code", cid, doc, head)
            run, start = [], True
            for tok in [*_TOKEN.findall(p), "."]:
                low = tok.lower()
                if not _WORD.fullmatch(tok) or boring(low) or boring(base.get(low, low)):
                    if run:
                        seqs.append((cid, doc, head, run))
                    run, start = [], tok in ".!?:;|\n–—•"
                    continue
                run.append((base[low], tok, not start and tok[0].isupper() and not head))
                start = False
    for cid, doc, head, run in seqs:
        for i, (key, tok, cap) in enumerate(run):
            single[key] += 1
            t = add(key, tok if cap else tok.lower(), "term", cid, doc, head)
            t["capital"] += cap
            if i + 1 < len(run):
                pairs[key, run[i + 1][0]] += 1
    # two words that are mostly seen together are one term
    total = sum(single.values()) or 1
    glued = {}
    for (a, b), n in pairs.items():
        if a != b and n >= 2 and n / min(single[a], single[b]) >= 0.3 and math.log(n * total / (single[a] * single[b])) > 2:
            glued[a, b] = n
    inside = Counter()
    for cid, doc, head, run in seqs:
        i = 0
        while i + 1 < len(run):
            pair = (run[i][0], run[i + 1][0])
            if pair in glued:
                both = run[i][2] and run[i + 1][2]  # abbreviations keep their capitals: "API key"
                shown = " ".join(w if both or sum(c.isupper() for c in w) > 1 else w.lower() for _, w, _ in run[i:i + 2])
                t = add(" ".join(pair), shown, "phrase", cid, doc, head)
                t["capital"] += both
                inside.update(pair)
                i += 2
            else:
                i += 1
    n = len(chunks)
    out = {}
    for key, t in found.items():
        times, df = sum(t["chunks"].values()), len(t["chunks"])
        if t["kind"] == "term" and inside[key] >= 0.6 * times:
            continue  # it hardly occurs outside its phrase
        if times < 2 or t["kind"] == "term" and len(key) < 4 and not t["capital"] or n > 20 and df > 0.5 * n:
            continue
        name = t["capital"] >= 0.6 * times
        weight = {"code": 1.6, "phrase": 1.9, "term": 1.0}[t["kind"]] * (1.5 if name else 1) * (1 + min(1.5, 3 * t["head"] / times))
        out[key] = {"label": _label(key, t, name), "kind": "name" if name and t["kind"] != "code" else t["kind"], "chunks": t["chunks"],
                    "docs": t["docs"], "times": times, "score": weight * (1 + math.log(times)) * math.log(1 + n / df) * min(1, df / 2 + 0.35)}
    _names(found, out)
    return out


def _label(key: str, t: dict, name: bool) -> str:
    """How a term is written: the dictionary form when it occurs, else the most frequent one."""
    if t["kind"] == "code":
        return t["labels"].most_common(1)[0][0]
    same = [s for s, _ in t["labels"].most_common() if s.lower() == key]
    if name:
        return next((s for s in same if s[0].isupper()), t["labels"].most_common(1)[0][0])
    return same[0] if same and t["kind"] == "term" else t["labels"].most_common(1)[0][0]


def _names(found: dict[str, dict], out: dict[str, dict]):
    """A name inside a phrase keeps its capital: "Flintbox engine"."""
    for key, t in out.items():
        if t["kind"] == "phrase":
            words = t["label"].split(" ")
            for i, k in enumerate(key.split(" ")):
                one = found.get(k)
                if one and i < len(words) and words[i].islower() and one["capital"] >= 0.3 * sum(one["chunks"].values()):
                    words[i] = words[i][0].upper() + words[i][1:]
            t["label"] = " ".join(words)


# ------------------------------------------------------------------ connections and topics
def links(top: list[str], found: dict[str, dict], n: int, per: int = 4) -> list[tuple[str, str, float, int]]:
    """(a, b, strength, passages in common): for every term its strongest few."""
    where = defaultdict(list)
    for k in top:
        for c in found[k]["chunks"]:
            where[c].append(k)
    both = Counter()
    for ks in where.values():
        ks.sort()
        both.update((a, b) for i, a in enumerate(ks) for b in ks[i + 1:])
    best = defaultdict(list)
    for (a, b), m in both.items():
        x, y = set(a.split()), set(b.split())
        if x < y or y < x:  # "pump" and "pump station" say nothing about each other
            continue
        pa, pb = len(found[a]["chunks"]), len(found[b]["chunks"])
        npmi = math.log(m * n / (pa * pb)) / max(1e-9, -math.log(m / n)) if m < n else 1.0
        if npmi > 0.05:
            s = npmi * (1 + math.log(m))
            best[a].append((s, b, m))
            best[b].append((s, a, m))
    out = {}
    for a, ls in best.items():
        for s, b, m in sorted(ls, reverse=True)[:per]:
            out[min(a, b), max(a, b)] = (s, m)
    return [(a, b, s, m) for (a, b), (s, m) in sorted(out.items())]


def topics(keys: list[str], edges: list[tuple[str, str, float, int]]) -> dict[str, int]:
    """Louvain: groups with many connections inside and few between them. Always the same result for the same input."""
    group = {k: i for i, k in enumerate(keys)}
    graph = {k: Counter() for k in keys}
    for a, b, s, _ in edges:
        graph[a][b] += s
        graph[b][a] += s
    total = sum(sum(g.values()) for g in graph.values()) / 2
    if not total:
        return group
    member = {k: [k] for k in keys}
    while True:
        deg = {k: sum(g.values()) for k, g in graph.items()}
        com = {k: k for k in graph}
        size = dict(deg)
        moved = again = True
        rounds = 0
        while again and rounds < 30:
            again, rounds = False, rounds + 1
            for k in graph:
                old = com[k]
                size[old] -= deg[k]
                to = Counter()
                for o, w in graph[k].items():
                    if o != k:
                        to[com[o]] += w
                gain = lambda c: to[c] - size[c] * deg[k] / (2 * total)
                new = max([old, *to], key=lambda c: (round(gain(c), 9), c == old, str(c)))
                size[new] += deg[k]
                if new != old:
                    com[k], again = new, True
        moved = len(set(com.values())) < len(graph)
        if not moved:
            break
        merged, inside = defaultdict(Counter), defaultdict(list)
        for k, c in com.items():
            inside[c] += member[k]
            for o, w in graph[k].items():
                merged[c][com[o]] += w
        graph, member = {c: merged[c] for c in inside}, dict(inside)
    for i, ks in enumerate(sorted(member.values(), key=lambda m: (-len(m), min(keys.index(k) for k in m)))):
        for k in ks:
            group[k] = i
    return group


def build(chunks: list[tuple[int, int, str]], titles: dict[int, str], limit: int = 80) -> dict:
    found = terms(chunks)
    top = sorted(found, key=lambda k: (-found[k]["score"], k))[:limit]
    edges = links(top, found, len(chunks))
    tied = {k for e in edges for k in e[:2]}
    top = [k for k in top if k in tied] or top  # a term without connections is no part of a graph
    group = topics(top, edges)
    sizes = Counter(group.values())
    keep = [g for g, n in sizes.most_common() if n >= 3][:GROUPS]
    place = {g: i for i, g in enumerate(keep)}
    nodes = [{"id": k, "label": found[k]["label"], "kind": found[k]["kind"], "times": found[k]["times"], "passages": len(found[k]["chunks"]),
              "docs": [d for d, _ in found[k]["docs"].most_common()], "group": place.get(group[k], -1)} for k in top]
    groups = []
    for g in keep:
        mine = [n for n in nodes if n["group"] == place[g]]
        weight = Counter()
        for a, b, s, _ in edges:
            if group[a] == group[b] == g:
                weight[a] += s
                weight[b] += s
        named = sorted(mine, key=lambda n: (-weight[n["id"]] * found[n["id"]]["score"], n["id"]))
        groups.append({"id": place[g], "name": " · ".join(n["label"] for n in named[:2]), "size": len(mine)})
    return {"nodes": nodes, "groups": groups, "docs": [{"id": d, "title": t} for d, t in titles.items()],
            "edges": [{"a": a, "b": b, "strength": round(s, 3), "passages": m} for a, b, s, m in edges],
            "_chunks": {k: found[k]["chunks"] for k in top}}


# ------------------------------------------------------------------ of a knowledge base
def graph(cid: str, limit: int = 0) -> dict:
    """The graph of a knowledge base; made again only when its contents changed. limit 0: as many terms as suit its size."""
    c = rag.get_collection(cid)
    if not c:
        raise KeyError(cid)
    limit = min(LIMITS, key=lambda x: abs(x - (limit or (40 if c["n_chunks"] < 200 else 80))))
    key = (cid, limit)
    with _lock:
        with rag._lock:
            rows = rag.db().execute("SELECT id, doc FROM chunks WHERE coll=? ORDER BY doc, ord", (cid,)).fetchall()
            v = rag.db().execute("SELECT rev, created FROM collections WHERE id=?", (cid,)).fetchone()
            state = (len(rows), *(v or ()))  # the ids of passages are used again, so they do not tell
            hit = _cache.get(key)
            if hit and hit["_state"] == state:
                return hit
            step = max(1, math.ceil(len(rows) / MAX_CHUNKS))
            ids = [r["id"] for r in rows[::step]]
            texts = {}
            for i in range(0, len(ids), 500):
                part = ids[i:i + 500]
                texts.update((r["id"], (r["id"], r["doc"], r["text"])) for r in rag.db().execute(
                    f"SELECT id, doc, text FROM chunks WHERE id IN ({','.join('?' * len(part))})", part))
            titles = {r["id"]: r["title"] for r in rag.db().execute("SELECT id, title FROM docs WHERE coll=? ORDER BY title", (cid,))}
        out = {**build([texts[i] for i in ids if i in texts], titles, limit), "collection": cid, "name": c["name"], "chunks": len(rows),
               "read": len(ids), "limit": limit, "_state": state}
        if len(_cache) > 12:
            _cache.clear()
        _cache[key] = out
        return out


def public(g: dict) -> dict:
    return {k: v for k, v in g.items() if not k.startswith("_")}


def passages(cid: str, term: str, other: str = "", limit: int = 0, n: int = 6) -> list[dict]:
    """The passages a term is in, or two terms together, those with the most mentions first."""
    g = graph(cid, limit)
    a = g["_chunks"].get(term)
    b = g["_chunks"].get(other) if other else a
    if a is None or b is None:
        raise KeyError(term)
    ids = sorted((c for c in a if c in b), key=lambda c: (-min(a[c], b[c]), -a[c] - b[c], c))[:n]
    with rag._lock:
        rows = {r["id"]: r for r in rag.db().execute(
            f"""SELECT c.id, c.text, c.ord, d.title, d.path FROM chunks c JOIN docs d ON d.id=c.doc
                WHERE c.id IN ({','.join('?' * len(ids))})""", ids)}
    return [{"title": rows[i]["title"], "path": rows[i]["path"], "part": rows[i]["ord"] + 1, "text": rows[i]["text"]} for i in ids if i in rows]
