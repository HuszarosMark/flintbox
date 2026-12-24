"""The search benchmark (scripts/rag_eval) as a regression test: keyword search only, so no model is needed.

Only the groups whose documents never change count (questions.FROZEN). The limits are a little below what the search
reaches now; a change that loses more than that is a step back. Search by meaning and the ranking model need a model
server and are measured by hand (docs/rag.md, *How good is it?*)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

EVAL = Path(__file__).resolve().parent.parent / "scripts" / "rag_eval"
sys.path.insert(0, str(EVAL))

from questions import FROZEN, Q  # noqa: E402
from run import answer_ok  # noqa: E402

# in the first five results, at least
LIMITS = {"hu": 0.44, "code": 0.95, "plain": 0.9, "eng": 0.85}

SCRIPT = """
import asyncio, json, sys
sys.path.insert(0, sys.argv[1])
from run import evaluate

async def echo(system, user):  # a model that repeats the first excerpt
    return user.split("\\n---\\n")[0]

r = asyncio.run(evaluate(None, groups=sys.argv[2].split(","), answer=echo))
print(json.dumps({k: v for k, v in r.items() if not k.startswith("_")}))
"""


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    env = {**os.environ, "FLINTBOX_HOME": str(tmp_path_factory.mktemp("rag-eval")), "CUDA_VISIBLE_DEVICES": "",
           "PYTHONIOENCODING": "utf-8"}
    out = subprocess.run([sys.executable, "-c", SCRIPT, str(EVAL), ",".join([*FROZEN, "none"])], env=env,
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert out.returncode == 0, out.stderr[-3000:]
    return json.loads(out.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("group", FROZEN)
def test_keyword_search_finds_the_passage(result, group):
    ranks = result[group]
    share = sum(0 < r <= 5 for r in ranks) / len(ranks)
    assert share >= LIMITS[group], f"{group}: {share:.0%} in the first five, at least {LIMITS[group]:.0%} expected"


def test_every_question_names_words_its_document_has():
    docs = {f.name: f.read_text(encoding="utf-8") for f in [*EVAL.glob("hu/*.md"), *EVAL.glob("en/*.md")]}
    for group, question, doc, needs in Q:
        if group in ("hu", "plain", "eng") or group == "cross" and doc in docs:
            text = " ".join(docs[doc].split())
            assert all(n in text for n in needs.split("&&")), (question, needs)


def test_the_answers_are_scored(result):
    a = result["answers"]
    assert set(a) == {*FROZEN, "none"} and not any(a["none"])  # repeating an excerpt is not "it is not there"
    assert sum(a["eng"]) >= len(a["eng"]) // 2


def test_what_counts_as_a_right_answer():
    assert answer_ok("hu", "húsz munkanap", "Az alapszabadság **húsz munkanap** [1].")
    assert not answer_ok("hu", "húsz munkanap", "Huszonöt nap.")
    assert answer_ok("none", "", "Ez nincs benne a tudásbázisban.")
    assert answer_ok("none", "", "The excerpts do not contain this; it is not in the knowledge base.")
    assert not answer_ok("none", "", "There are 40 parking spaces.")
    assert answer_ok("code", "KX-55&&Zajszint", "The KX-55 has a 200 l tank.")  # a column name is not expected in the answer
