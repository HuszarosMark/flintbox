"""Measure Flintbox's document search: how often is the passage that answers a question among the results?

    python scripts/rag_eval/run.py                                         keyword search only, no model needed
    python scripts/rag_eval/run.py --embed http://127.0.0.1:8191/v1 --model bge-m3 [--rerank http://127.0.0.1:8192]
    python scripts/rag_eval/run.py --docs DIR                              a frozen copy of docs/, to compare versions

The documents are invented (Hungarian company rules, a product table, a parts list) or Flintbox's own documentation.
Everything runs in a temporary data folder; the user's knowledge bases are not touched. A hit needs the right document
and the words the answer is in; for tables also the column names, without which a number says nothing."""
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


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--embed", default="", help="address of an OpenAI-compatible embedding server")
    ap.add_argument("--model", default="bge-m3")
    ap.add_argument("--rerank", default="", help="address of a llama-server started with --reranking")
    ap.add_argument("--docs", default=str(HERE.parent.parent / "docs"))
    ap.add_argument("--cache", default="", help="file that keeps the embeddings between runs")
    ap.add_argument("--chunk", type=int, default=0, help="characters per chunk")
    ap.add_argument("--misses", action="store_true", help="list the questions whose passage is not among the first five")
    a = ap.parse_args()
    home = tempfile.mkdtemp(prefix="flintbox-rag-eval-")
    os.environ["FLINTBOX_HOME"] = home
    from questions import Q

    from flintbox import config, rag, tasks
    config.ensure_dirs()
    if a.embed:
        config.save({**config.load(), "providers": [{"id": "e", "name": "E", "base_url": a.embed, "api_key": "", "models": [a.model]}]})
    if a.rerank:
        from flintbox import rerank
        rerank.use(a.rerank)
    known = pickle.loads(Path(a.cache).read_bytes()) if a.cache and Path(a.cache).exists() else {}
    if a.cache:
        real = rag.embed

        async def embed(provider, model, texts, kind="doc"):
            if new := [t for t in dict.fromkeys(texts) if (model, kind, t) not in known]:
                known.update({(model, kind, t): v for t, v in zip(new, await real(provider, model, new, kind))})
            return [known[model, kind, t] for t in texts]
        rag.embed = embed
    src = Path(home) / "corpus"
    shutil.copytree(HERE / "hu", src)
    for f in Path(a.docs).glob("*.md"):
        shutil.copy(f, src / f.name)
    tables(src)
    c = rag.create_collection("eval", "", "e" if a.embed else "", a.model if a.embed else "")
    if a.chunk:
        rag.update_collection(c["id"], chunk_chars=a.chunk)
    rag.set_sources(c["id"], add=[str(src)])
    t0 = time.time()
    t = rag.start_index(c["id"])
    await asyncio.wait({t._task})
    if t.status != "done" or t.result["errors"]:
        sys.exit(f"indexing failed: {t.error or t.result['errors']}")
    print(f"{t.result['files']} documents, {t.result['chunks']} chunks, indexed in {time.time() - t0:.0f} s")
    flat = lambda s: " ".join(s.split())
    ranks: dict[str, list[int]] = {}
    took, chars = [], []
    for group, question, doc, needs in Q:
        t0 = time.perf_counter()
        hits = await rag.search(question, [c["id"]], k=10)
        took.append(time.perf_counter() - t0)
        chars.append(sum(len(h["text"]) for h in hits[:5]))
        rank = next((i for i, h in enumerate(hits, 1) if h["title"] == doc and all(n in flat(h["text"]) for n in needs.split("&&"))), 0)
        ranks.setdefault(group, []).append(rank)
        if a.misses and not 0 < rank <= 5:
            print(f"  {group:5} rank {rank or '-'}: {question}  ({doc}; first: {hits[0]['title'] if hits else '-'})")
    ranks["all"] = [r for v in ranks.values() for r in v]
    print(f"{'group':6}{'n':>4}{'first':>8}{'in 3':>8}{'in 5':>8}{'MRR':>8}")
    for g, v in ranks.items():
        share = lambda k, v=v: f"{sum(0 < r <= k for r in v) / len(v):.0%}"
        print(f"{g:6}{len(v):4}{share(1):>8}{share(3):>8}{share(5):>8}{sum(1 / r for r in v if r) / len(v):8.3f}")
    print(f"search: median {sorted(took)[len(took) // 2] * 1000:.0f} ms, slowest {max(took) * 1000:.0f} ms; five results: "
          f"{sum(chars) // len(chars)} characters")
    if a.cache:
        Path(a.cache).write_bytes(pickle.dumps(known))
    tasks.TASKS.clear()
    rag.db().close()
    shutil.rmtree(home, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
