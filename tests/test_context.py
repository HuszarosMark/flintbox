"""Long conversations with a small context: what is summarized, how often, and that nothing the model needs gets lost."""
import json

import pytest

from flintbox import config, store
from flintbox.agent import REQUEST, _est
from tests.test_reasoning import talk, user, world  # noqa: F401  (world is a fixture)

QUESTION = "Which day needs a doctor's note?"


def step(i, size=8000):
    """One search of the model and its result."""
    call = {"id": f"c{i}", "type": "function", "function": {"name": "knowledge_search", "arguments": '{"query": "q"}'}}
    return ({"role": "assistant", "content": "", "reasoning": f"thought {i}", "tool_calls": [call]},
            {"role": "tool", "tool_call_id": f"c{i}", "name": "knowledge_search", "content": f"result {i} " + "x" * size})


@pytest.fixture
def small(world, monkeypatch):  # noqa: F811
    def make(answers=(), **kw):
        a, asked = world(context=16384, answers=answers, **kw)
        monkeypatch.setattr(a, "system_prompt", lambda: "s" * 6000)
        return a, asked
    return make


def test_a_long_search_is_not_summarized_at_every_step(small, run):
    a, asked = small([{"content": "the summary"}] * 12)
    talk(a, user(QUESTION))
    for i in range(12):
        talk(a, *step(i))
        api = run(a.build_context([]))
        assert _est(api) < 16384 - 2048
        assert QUESTION in json.dumps(api, ensure_ascii=False)  # however often it was summarized
        assert f"result {i} " in json.dumps(api)  # the newest result is whole
    assert 1 <= len(asked) <= 6


def test_an_empty_summary_does_not_lose_the_conversation(small, run):
    a, _ = small([{"reasoning_content": "only thoughts"}] * 9)
    talk(a, user(QUESTION))
    for i in range(4):
        talk(a, *step(i))
    run(a.build_context([]))
    s = a.meta()["summary"]
    assert "result" in s and s.endswith(REQUEST + QUESTION) and s.count(REQUEST) == 1


def test_the_beginning_stays_the_same_while_old_results_are_shortened(small, run, monkeypatch):
    a, _ = small()

    async def compact(*_a):
        return None
    monkeypatch.setattr(a, "compact", compact)
    talk(a, user(QUESTION))
    before, changed = [], 0
    for i in range(15):
        talk(a, *step(i, 1500))
        api = run(a.build_context([]))
        changed += api[:len(before)] != before
        before = api
    assert changed <= 5  # it was every step


@pytest.mark.parametrize("own", [True, False])
def test_titles_and_summaries_are_asked_for_without_thinking_only_from_the_own_engine(world, run, own):  # noqa: F811
    a, asked = world(own=own, answers=[{"content": "Title"}])
    assert run(a.llm().simple("s", "u", 40, think=False)) == "Title"
    assert asked[0].get("chat_template_kwargs") == ({"enable_thinking": False} if own else None)


@pytest.mark.parametrize("default, chosen, sent", [("auto", None, None), ("auto", "off", False), ("auto", "on", True), ("off", None, False),
                                                   ("off", "auto", None), ("off", "on", True), ("nonsense", None, None)])
def test_whether_the_model_thinks_is_chosen_for_a_conversation(world, run, monkeypatch, default, chosen, sent):  # noqa: F811
    """The choice next to the message box counts, else the default from the settings; "auto" leaves it to the model."""
    a, asked = world(answers=[{"content": "42"}])
    monkeypatch.setitem(config.load(), "thinking", default)
    if chosen:
        store.update_session(a.session_id, meta={"thinking": chosen})
    run(a.run_turn("what is 6 * 7?"))
    assert asked[0].get("chat_template_kwargs") == (None if sent is None else {"enable_thinking": sent})


@pytest.mark.parametrize("own, answer", [(True, "42"), (False, "")])
def test_an_answer_lost_in_thought_is_asked_for_again(world, run, own, answer):  # noqa: F811
    a, asked = world(own=own, answers=[{"reasoning_content": "hm"}, {"content": "42"}])
    assert run(a.llm().simple("s", "u")) == answer
    assert ["chat_template_kwargs" in r for r in asked] == ([False, True] if own else [False])


def test_a_summary_replaces_messages_but_the_store_keeps_them(small, run):
    a, _ = small([{"content": "the summary"}] * 3)
    talk(a, user(QUESTION))
    for i in range(4):
        talk(a, *step(i))
    run(a.build_context([]))
    assert len(store.get_messages(a.session_id)) == 9 and a.meta()["compact_from"] > 0
