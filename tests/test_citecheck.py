"""The check of an answer against the excerpts it cites (citecheck.py), and the numbers the excerpts get."""
import json

import pytest

from flintbox import citecheck, rag
from flintbox.tools import knowledge  # noqa: F401 - registers its tool
from test_agent_loop import answer, cfg, make, scripted, tc  # noqa: F401 - fixtures

SRC = {1: "leave.md (C:/d/leave.md, part 1/2)\nIllness: a doctor's note is needed from the third day, and has to be handed in within three days. 85 forint per km.",
       2: "kx.md (C:/d/kx.md, part 2/3)\nE21 means the pressure sensor has failed (part PS-118). Oil is changed every 4000 hours, 3,8 litres. A KX-40 costs 1 584 000 Ft.",
       3: "abroad.md (C:/d/abroad.md, part 1/1)\nEvente legfeljebb harminc nap engedélyezhető, hetvenkét órán belül, huszonöt euró. 220 euros in Paris."}


def kinds(text, question=""):
    return [(d["kind"], d["what"], d["where"]) for d in citecheck.check(text, SRC, question)]


@pytest.mark.parametrize("text", [
    "From the **3rd** day [1].", "You need a note from day 3. [1]", "Oil change every 4 000 hours [2].", "Oil change every 4,000 hours [2].",
    "Az E21-es hiba a nyomásérzékelőé: PS‑118 [2].", "A KX-40-ben 3.8 liter olaj van [2].", "Ára 1.584.000 Ft [2].", "Legfeljebb 30 nap [3].",
    "72 órán belül [3], 25 euró [3].", "| Paris | 220 euros | [3] |", "Two rules apply, see [1, 2] and [1-3].",
    "For 10 days that is 10 × 85 = 850 forint [1].", "```\nprint(99999)\n```", "Nothing with a figure [1].", "See [the docs](https://example.com/2024/57)."])
def test_right_answers_are_left_alone(text):
    assert kinds(text, "How much for 10 days?") == []


def test_a_wrong_figure_is_found():
    assert kinds("Oil is changed every 6000 hours [2].") == [("figure", ["6000"], [])]
    assert kinds("The part is PS-119 [2].") == [("figure", ["PS-119"], [])]
    assert kinds("It is 95 forint per km.") == [("figure", ["95"], [])]  # without a citation too
    assert kinds("Legfeljebb 40 nap [3].") == [("figure", ["40"], [])]


def test_a_figure_from_another_excerpt_and_an_excerpt_that_does_not_exist():
    assert kinds("The budget is 220 euros [1].") == [("elsewhere", ["220"], [3])]
    assert kinds("The budget is 220 euros [7].") == [("source", ["[7]"], [])]


def test_a_figure_from_the_question_is_no_doubt():
    assert kinds("There is no KX-500 in the list [2].", "What does the KX-500 cost?") == []


def test_statements_keep_their_citation_behind_the_full_stop():
    s = citecheck.statements("# Title\nA note is needed from the third day. [1]\n- **Oil:** every 4000 hours [2]\n|---|---|\n| a | 5 | [3] |")
    assert [x["cites"] for x in s] == [[1], [2], [3]]


def hit(title, part=1, text="text"):
    return {"text": text, "path": title, "title": title, "part": part, "parts": 9, "collection": "C"}


def test_excerpts_found_again_keep_their_number():
    first = rag.format_hits([hit("a"), hit("b")])
    known = citecheck.excerpts(first)
    assert list(known) == [1, 2]
    again = rag.format_hits([hit("c"), hit("b"), hit("d")], known=known)
    assert [line[:5] for line in again.splitlines() if line.startswith("[")] == ["[3] c", "[2] b", "[4] d"]
    assert rag.format_hits([hit("b"), hit("a")], known=known).count("[1] a") == 1


def test_a_long_text_with_brackets_is_one_excerpt():
    assert list(citecheck.excerpts(rag.format_hits([hit("a", text="see\n\n[5] no excerpt\n\n---\n\n[6] neither"), hit("b")]))) == [1, 2]


def test_the_agent_reports_what_the_sources_do_not_say(make, monkeypatch, run):  # noqa: F811
    a, _, events = make(app="rag", collections=["c"], web=False)
    found = [[hit("a", text="Oil every 4000 hours.")], [hit("a", text="Oil every 4000 hours."), hit("b", text="The belt gives 9 mm.")]]

    async def search(*_, **__):
        return [dict(h) for h in found.pop(0)]
    monkeypatch.setattr(rag, "search", search)
    monkeypatch.setattr(rag, "list_collections", lambda: [{"id": "c", "name": "C", "n_docs": 2, "description": ""}])
    asked = scripted(monkeypatch, lambda m, n: answer(calls=[tc("knowledge_search", {"query": "belt"})]) if n == 1 else
                     answer("Oil every 5000 hours [1]. The belt gives 9 mm [2]."))
    run(a.run_turn("How often?"))
    assert "[2] b" in json.dumps(asked[1]) and "[3]" not in json.dumps(asked[1])
    [ev] = [e for e in events if e["type"] == "doubts"]
    assert [(d["kind"], d["what"]) for d in ev["items"]] == [("figure", ["5000"])]
    assert a.history()[-1]["doubts"] == ev["items"]  # still there when the conversation is opened again


def rag_chat(make, monkeypatch, replies, engine="e1", **meta):  # noqa: F811
    a, _, events = make(app="rag", collections=["c"], web=False, **meta)
    a.cfg["providers"][0]["engine"] = engine

    async def search(*_, **__):
        return [hit("a", text="Oil every 4000 hours, by an engineer.")]
    monkeypatch.setattr(rag, "search", search)
    monkeypatch.setattr(rag, "list_collections", lambda: [{"id": "c", "name": "C", "n_docs": 1, "description": ""}])

    async def same(self):
        return 32768
    monkeypatch.setattr("flintbox.llm.LLM.real_context", same)
    replies = list(replies)
    return a, events, scripted(monkeypatch, lambda m, n: replies.pop(0))


RIGHT = "The oil is changed every 4000 hours [1].\nAnybody in the house may change the oil [1].\nThe oil has to be a green one [1]."


def test_the_model_takes_back_what_the_source_does_not_say(make, monkeypatch, run):  # noqa: F811
    a, events, asked = rag_chat(make, monkeypatch, [answer(RIGHT), answer("1. yes\n2. no – by an engineer\n3. missing")])
    assert run(a.run_turn("How often?")) == RIGHT
    [ev] = [e for e in events if e["type"] == "doubts"]
    assert [(d["kind"], d["what"]) for d in ev["items"]] == [("other", ["by an engineer"]), ("missing", [])]
    assert "2. Anybody in the house" in asked[1][-1]["content"]
    history = a.history()
    assert [m["role"] for m in history] == ["user", "assistant"] and history[-1]["doubts"] == ev["items"]  # the question of the check is not kept


@pytest.mark.parametrize("engine, on", [("", True), ("e1", False)])
def test_other_services_and_the_switch_cost_no_second_request(make, monkeypatch, run, engine, on):  # noqa: F811
    a, events, asked = rag_chat(make, monkeypatch, [answer(RIGHT)], engine)
    a.cfg["rag"] = {**a.cfg["rag"], "check": on}
    run(a.run_turn("How often?"))
    assert len(asked) == 1 and not [e for e in events if e["type"] in ("doubts", "error")]


def test_a_check_that_fails_does_not_touch_the_answer(make, monkeypatch, run):  # noqa: F811
    a, events, asked = rag_chat(make, monkeypatch, [answer(RIGHT)])  # the second request finds no reply: an exception
    assert run(a.run_turn("How often?")) == RIGHT
    assert len(asked) == 2 and not [e for e in events if e["type"] in ("doubts", "error")]


def test_every_line_of_the_reply_is_read():
    items = [{"text": str(n), "cites": []} for n in range(1, 6)]
    got = citecheck.read("1. missing\n2. no – something\n**3.** Missing\n4: yes\n5. skip\n9. no", items)
    assert [(d["text"], d["kind"]) for d in got] == [("1", "missing"), ("2", "other"), ("3", "missing")]


def test_an_answer_without_knowledge_bases_is_not_checked(make, monkeypatch, run):  # noqa: F811
    a, _, events = make()
    scripted(monkeypatch, lambda m, n: answer("It is 12345 metres."))
    run(a.run_turn("How high?"))
    assert not [e for e in events if e["type"] == "doubts"]
