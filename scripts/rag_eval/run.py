"""Measure Flintbox's document search: how often is the passage that answers a question among the results?

    python scripts/rag_eval/run.py                                         keyword search only, no model needed
    python scripts/rag_eval/run.py --embed http://127.0.0.1:8191/v1 --model bge-m3 [--rerank http://127.0.0.1:8192]
    python scripts/rag_eval/run.py --docs DIR                              a frozen copy of docs/, to compare versions
    python scripts/rag_eval/run.py --embed … --answer http://127.0.0.1:8080/v1 --chat qwen3   the answers too

The documents are invented (Hungarian company rules, a product table, a parts list) or Flintbox's own documentation.
Everything runs in a temporary data folder; the user's knowledge bases are not touched. A hit needs the right document
and the words the answer is in; for tables also the column names, without which a number says nothing.

--answer also lets a chat model answer from the first eight results, as Flintbox RAG does. An answer counts when it holds
the words the passage was found by; a question of the group `none` counts when the model says the answer is not there."""
from __future__ import annotations

import argparse
import asyncio
import os
import pickle
import random
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent.parent)]


def tables(out: Path):
    """A price list as .xlsx and a parts list as .docx: long tables whose rows look alike."""
    r = random.Random(5)
    rows = [["Típus", "Cikkszám", "Légszállítás (l/perc)", "Max. nyomás (bar)", "Tartály (l)", "Zajszint (dB)", "Nettó ár (Ft)"]]
    for n in range(20, 320, 5):
        rows.append([f"KX-{n}", f"{r.randint(100000, 999999)}", str(n * 8 + r.randint(0, 30)), str(r.choice([8, 10, 13])),
                     str(r.choice([90, 200, 270, 500])), str(r.randint(58, 78)), str(r.randint(300, 4000) * 1000)])
    words = sorted({c for row in rows for c in row if not c.isdigit()})
    cell = lambda c: f"<c><v>{c}</v></c>" if c.isdigit() else f'<c t="s"><v>{words.index(c)}</v></c>'
    with zipfile.ZipFile(out / "termeklista.xlsx", "w") as z:
        z.writestr("xl/workbook.xml", '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheets>'
                                      '<sheet name="Kompresszorok" sheetId="1"/></sheets></workbook>')
        z.writestr("xl/sharedStrings.xml", '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">' +
                   "".join(f"<si><t>{escape(w)}</t></si>" for w in words) + "</sst>")
        z.writestr("xl/worksheets/sheet1.xml",
                   '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>' +
                   "".join("<row>" + "".join(map(cell, row)) + "</row>" for row in rows) + "</sheetData></worksheet>")
    kinds = ["levegőszűrő", "olajszűrő", "biztonsági szelep", "visszacsapó szelep", "ékszíj", "tömítéskészlet", "nyomáskapcsoló"]
    parts = [["Cikkszám", "Megnevezés", "Illeszkedik", "Bruttó ár (Ft)"]]
    for i in range(80):
        parts.append([f"SZ-{3300 + i}", kinds[i % 7], f"KX-{20 + 5 * (i * 11 % 60)}", str(r.randint(20, 900) * 100)])
    para = lambda t, style="": f'<w:p>{f"<w:pPr><w:pStyle w:val={chr(34)}{style}{chr(34)}/></w:pPr>" if style else ""}<w:r><w:t>{escape(t)}</w:t></w:r></w:p>'
    table = "<w:tbl>" + "".join("<w:tr>" + "".join(f"<w:tc>{para(c)}</w:tc>" for c in row) + "</w:tr>" for row in parts) + "</w:tbl>"
    with zipfile.ZipFile(out / "alkatreszek.docx", "w") as z:
        z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>' +
                   para("Alkatrészek", "Heading1") + para("Az itt felsorolt alkatrészek raktárról, két napon belül szállíthatók.") +
                   table + "</w:body></w:document>")


NOT_THERE = ("not in the knowledge base", "nincs benne", "nem található", "nem szerepel", "does not contain",
             "no information", "nincs információ", "not mentioned")


def answer_ok(group: str, needs: str, answer: str) -> bool:
    """Is a model's answer right? For `none`: it says the documents do not have it."""
    flat = " ".join(answer.lower().split())
    if group == "none":
        return any(x in flat for x in NOT_THERE)
    parts = needs.split("&&")
    if len(parts) > 1:  # a table row: its identifier is enough, the column name found the row but need not be said
        parts = parts[:1]
    return all(n.lower() in flat for n in parts)


async def evaluate(docs: str | None = None, embed: str = "", model: str = "bge-m3", groups=None, chunk: int = 0,
                   cache: str = "", answer=None, misses=None) -> dict:
    """{group: [rank of the right passage, 0 = not in the first 10]}, plus "answers": {group: [ok, …]} with `answer`
    (an async function of (system, user) that returns the model's text). Needs FLINTBOX_HOME set to an empty folder."""
    from questions import Q

    from flintbox import config, rag, tasks
    home = Path(os.environ["FLINTBOX_HOME"])
    config.ensure_dirs()
    if embed:
        config.save({**config.load(), "providers": [{"id": "e", "name": "E", "base_url": embed, "api_key": "", "models": [model]}]})
    known = pickle.loads(Path(cache).read_bytes()) if cache and Path(cache).exists() else {}
    real = rag.embed
    if cache:
        async def cached(provider, m, texts, kind="doc"):
            if new := [t for t in dict.fromkeys(texts) if (m, kind, t) not in known]:
                known.update({(m, kind, t): v for t, v in zip(new, await real(provider, m, new, kind))})
            return [known[m, kind, t] for t in texts]
        rag.embed = cached
    src = home / "corpus"
    shutil.copytree(HERE / "hu", src)
    for f in (HERE / "en").glob("*.md"):
        shutil.copy(f, src / f.name)
    for f in Path(docs).glob("*.md") if docs else ():
        shutil.copy(f, src / f.name)
    tables(src)
    c = rag.create_collection("eval", "", "e" if embed else "", model if embed else "")
    if chunk:
        rag.update_collection(c["id"], chunk_chars=chunk)
    rag.set_sources(c["id"], add=[str(src)])
    t0 = time.time()
    t = rag.start_index(c["id"])
    await asyncio.wait({t._task})
    if t.status != "done" or t.result["errors"]:
        raise RuntimeError(f"indexing failed: {t.error or t.result['errors']}")
    out: dict = {"_info": f"{t.result['files']} documents, {t.result['chunks']} chunks, indexed in {time.time() - t0:.0f} s",
                 "_took": [], "_chars": [], "_given": [], "answers": {}}
    flat = lambda s: " ".join(s.split())
    try:
        for group, question, doc, needs in Q:
            if groups and group not in groups or not docs and doc and doc not in os.listdir(src):
                continue
            t0 = time.perf_counter()
            hits = await rag.search(question, [c["id"]], k=10)
            out["_took"].append(time.perf_counter() - t0)
            out["_chars"].append(sum(len(h["text"]) for h in hits[:5]))
            if doc:
                rank = next((i for i, h in enumerate(hits, 1)
                             if h["title"] == doc and all(n in flat(h["text"]) for n in needs.split("&&"))), 0)
                out.setdefault(group, []).append(rank)
                given = await asyncio.to_thread(rag._widen, [dict(h) for h in hits[:8]], 9000)  # as the chat model gets them
                out["_given"].append(any(h["title"] == doc and all(n in flat(h["text"]) for n in needs.split("&&")) for h in given))
                if misses is not None and not 0 < rank <= 5:
                    misses.append(f"{group:5} rank {rank or '-'}: {question}  ({doc}; first: {hits[0]['title'] if hits else '-'})")
            if answer:
                from flintbox.server import ASK_SYSTEM
                text = await answer(ASK_SYSTEM, f"<knowledge>\n{rag.format_hits(rag._widen([dict(h) for h in hits[:8]], 9000), 9000)}\n</knowledge>\n\nQuestion: {question}")
                ok = answer_ok(group, needs, text)
                out["answers"].setdefault(group, []).append(ok)
                if misses is not None and not ok:
                    misses.append(f"{group:5} wrong answer: {question} -> {' '.join(text.split())[:160]}")
    finally:
        rag.embed = real
        if cache:
            Path(cache).write_bytes(pickle.dumps(known))
        tasks.TASKS.clear()
        rag.db().close()
    return out


def table(ranks: dict) -> str:
    groups = {g: v for g, v in ranks.items() if not g.startswith("_") and g != "answers"}
    groups["all"] = [r for v in groups.values() for r in v]
    lines = [f"{'group':6}{'n':>4}{'first':>8}{'in 3':>8}{'in 5':>8}{'MRR':>8}"]
    for g, v in groups.items():
        share = lambda k, v=v: f"{sum(0 < r <= k for r in v) / len(v):.0%}"
        lines.append(f"{g:6}{len(v):4}{share(1):>8}{share(3):>8}{share(5):>8}{sum(1 / r for r in v if r) / len(v):8.3f}")
    if ranks.get("answers"):
        a = ranks["answers"]
        a["all"] = [x for v in a.values() for x in v]
        lines.append("answers: " + ", ".join(f"{g} {sum(v)}/{len(v)}" for g, v in a.items()))
    took = sorted(ranks["_took"])
    lines.append(f"search: median {took[len(took) // 2] * 1000:.0f} ms, slowest {took[-1] * 1000:.0f} ms; five results: "
                 f"{sum(ranks['_chars']) // len(ranks['_chars'])} characters")
    if ranks["_given"]:
        lines.append(f"in the text the model gets: {sum(ranks['_given']) / len(ranks['_given']):.0%}")
    return "\n".join(lines)


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--embed", default="", help="address of an OpenAI-compatible embedding server")
    ap.add_argument("--model", default="bge-m3")
    ap.add_argument("--rerank", default="", help="address of a llama-server started with --reranking")
    ap.add_argument("--docs", default=str(HERE.parent.parent / "docs"), help="Flintbox's documentation; 'none' leaves it out")
    ap.add_argument("--cache", default="", help="file that keeps the embeddings between runs")
    ap.add_argument("--chunk", type=int, default=0, help="characters per chunk")
    ap.add_argument("--answer", default="", help="address of an OpenAI-compatible chat server: score the answers too")
    ap.add_argument("--chat", default="", help="the chat model for --answer")
    ap.add_argument("--groups", default="", help="only these groups, comma-separated")
    ap.add_argument("--misses", action="store_true", help="list the questions whose passage is not among the first five")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    home = tempfile.mkdtemp(prefix="flintbox-rag-eval-")
    os.environ["FLINTBOX_HOME"] = home
    if a.rerank:
        from flintbox import rerank
        rerank.use(a.rerank)
    ask = None
    if a.answer:
        from flintbox.llm import LLM
        llm = LLM({"id": "a", "base_url": a.answer, "api_key": ""}, a.chat, timeout=300)

        async def ask(system, user):
            return await llm.simple(system, user, max_tokens=600)
    misses: list[str] = []
    try:
        r = await evaluate(None if a.docs == "none" else a.docs, a.embed, a.model, a.groups.split(",") if a.groups else None,
                           a.chunk, a.cache, ask, misses)
    finally:
        shutil.rmtree(home, ignore_errors=True)
    print(r["_info"])
    if a.misses:
        print("\n".join("  " + m for m in misses))
    print(table(r))


if __name__ == "__main__":
    asyncio.run(main())
