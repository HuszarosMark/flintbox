"""The chapter on the pipeline in the Flintbox RAG manual names many numbers. They have to be those of the code."""
import inspect
import re
from pathlib import Path

import pytest

from flintbox import config, doctext, pictures, rag, rerank
from flintbox.tools import knowledge

ROOT = Path(__file__).resolve().parents[1]
TEXT = (ROOT / "docs/manuals/src/rag.md").read_text(encoding="utf-8")
CHAPTER = re.sub(r"\s+", " ", TEXT.split("# The pipeline in technical detail\n")[1].split("\n# ")[0])
SEARCH = inspect.getsource(rag.search)


@pytest.mark.parametrize("said, true", [
    ("at most about 400 characters, 800 without", (rag.CHUNK, rag.CHUNK_WORDS) == (400, 800)),
    ("up to 300 pages per PDF", doctext.OCR_PAGES == 300),
    ("32 chunks per request", "range(0, len(chunks), 32)" in inspect.getsource(rag.start_index)),
    ("40 characters of 400", "size // 10" in inspect.getsource(rag.start_index)),
    ("6 requests per site", rag.WEB_CONC == 6),
    ("2 at a time; the text in pictures is read ahead for 20", (pictures.AT_ONCE, pictures.BATCH) == (2, 20)),
    ("Up to 24 chunks: 9,600 characters in all, but always at least 12; at most 2,400 of each",
     (rerank.FIRST, rerank.TEXT, rerank.LEAST, len(rerank._short("x" * 9999))) == (24, 9600, 12, 2400)),
    ("438 MB", round(rerank.MODEL["lfs"]["size"] / 1e6) == 438),
    ("stops after 10 idle minutes", rerank.IDLE == 600),
    ("tried again after 5 minutes", rerank.RETRY == 300),
    ("4 chunks at a time, on up to 8 threads", '"-np", "4"' in inspect.getsource(rerank._up) and "min(8," in inspect.getsource(rerank._up)),
    ("Up to 256 MB, about 65,000 chunks", rag.EXACT == 256 << 20 and round(rag.EXACT / 4096, -3) == 66000),
    ("use about 1 GB", rag.KEEP == 1 << 30),
    ("chooses 800 candidates", "n * 20" in inspect.getsource(rag._nearest)),
    ("`rag.k` (8)", config.DEFAULT_CONFIG["rag"]["k"] == 8),
    ("`rag.max_chars` (9,000)", config.DEFAULT_CONFIG["rag"]["max_chars"] == 9000),
    ("returns 6 results unless the model asks for another number (15 at most)", "k or 6), 15)" in inspect.getsource(knowledge)),
    ("at least 3,000 and at most 14,000", "max(3000, min(14000" in inspect.getsource(knowledge)),
    ("at most 16 words joined with OR", rag._fts_query(" ".join(f"word{i}" for i in range(30))).count(" OR ") == 15),
    ("score = 1 / (60 + rank by words) + 2 / (60 + rank by identifier) + 1.5 / (60 + rank by meaning)",
     "weight / (60 + r)" in SEARCH and "_fts_query(query), 40))" in SEARCH and "_code_query(query), 10), 2)" in SEARCH and "[:40]], 1.5)" in SEARCH),
    ("the best 40 of all chosen knowledge bases with the same embedding model together", "_nearest, c[\"id\"], vecs[key], 40)" in SEARCH),
    ("both, because they are shorter than three characters", rag._fts_query("KX-40") == "" and rag._code_query("KX-40") == '"KX-40"'),
    ("| **0.0406** | | First by identifier only | 2/60 | 0.0333 | | First by words only | 1/60 | 0.0167 |", round(1.5 / 60 + 1 / 64, 4) == 0.0406),
])
def test_the_manual_says_what_the_code_does(said, true):
    assert said in CHAPTER, "the manual was changed: change this test too"
    assert true, "the code was changed: change the manual too"
