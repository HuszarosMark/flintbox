"""How fast a model writes: measured per answer and shown under it."""
import json

import httpx
import pytest

from flintbox import llm


def test_the_servers_own_figures_win():
    assert llm.speed({"completion_tokens": 5}, {"predicted_n": 406, "predicted_ms": 14300.0}, 99) == {"tokens": 406, "seconds": 14.3}


def test_other_servers_are_timed():
    assert llm.speed({"completion_tokens": 100}, {}, 4.0) == {"tokens": 100, "seconds": 4.0}


@pytest.mark.parametrize("usage, timings, seconds", [
    ({}, {}, 5), ({"completion_tokens": 50}, {}, 0.01), ({"completion_tokens": None}, {}, 5), ({}, {"predicted_n": "?"}, 5)])
def test_unknown_is_not_invented(usage, timings, seconds):
    assert llm.speed(usage, timings, seconds) == {}


def test_a_streamed_answer_carries_its_speed(run, monkeypatch):
    events = [{"choices": [{"delta": {"content": "Hi"}}]}, {"choices": [{"delta": {"content": " there"}, "finish_reason": "stop"}]},
              {"choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 2}, "timings": {"predicted_n": 2, "predicted_ms": 100}}]
    text = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
    real = httpx.AsyncClient
    monkeypatch.setattr(llm.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=text)), **kw))
    r = run(llm.LLM({"base_url": "http://127.0.0.1:1/v1", "api_key": ""}, "m").complete([{"role": "user", "content": "x"}]))
    assert r["content"] == "Hi there" and r["speed"] == {"tokens": 2, "seconds": 0.1}
