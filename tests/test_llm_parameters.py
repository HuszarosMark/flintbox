"""Services that want other parameters for their newer models (OpenAI's o series and GPT-5)."""
import json

import httpx
import pytest

from flintbox import llm


@pytest.fixture
def picky(monkeypatch):
    """A service that refuses max_tokens first and then the temperature."""
    seen = []

    def answer(request):
        body = json.loads(request.content)
        seen.append(body)
        if "max_tokens" in body:
            return httpx.Response(400, json={"error": {"message": "Unsupported parameter: 'max_tokens'. Use 'max_completion_tokens' instead."}})
        if "temperature" in body:
            return httpx.Response(400, json={"error": {"message": "'temperature' does not support 0.6. Only the default (1) value is supported."}})
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"hi"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n')
    real = httpx.AsyncClient
    monkeypatch.setattr(llm.httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(answer)))
    monkeypatch.setattr(llm, "_other", {})
    return seen


def test_refused_parameters_are_learned_once(run, picky):
    m = llm.LLM({"id": "x", "base_url": "https://api.example.com/v1"}, "new-model")
    assert run(m.complete([{"role": "user", "content": "hi"}], max_tokens=50))["content"] == "hi"
    assert len(picky) == 3 and picky[-1]["max_completion_tokens"] == 50 and "temperature" not in picky[-1]
    run(m.complete([{"role": "user", "content": "hi"}]))
    assert len(picky) == 4, "the second message asked with the refused parameters again"


@pytest.mark.parametrize("error", ["HTTP 400: messages is empty", "HTTP 500: max_completion_tokens", "HTTP 400: temperature must be below 2"])
def test_other_errors_are_not_asked_again(error, monkeypatch):
    monkeypatch.setattr(llm, "_other", {})
    assert not llm.learn("b", "m", error)
