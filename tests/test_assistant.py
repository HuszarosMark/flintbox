"""assistant: the chat assistants of Data Prep and Model Builder – the tool loop with a fake model (no network for the
page tools), the safety of web access, images, and the changes that go back to the page."""
import asyncio
import json

import pytest

from flintbox import adapt, assistant, auth, builder, dataprep, train


class Scripted:
    """A fake model that answers with a fixed list of turns: tool calls ({"call": name, "args": {...}}) or a text."""
    model = "fake"

    def __init__(self, turns):
        self.turns, self.seen = list(turns), []

    async def complete(self, messages, tools=None, temperature=0.6, max_tokens=4096, extra=None, **kw):
        self.seen.append({"messages": json.loads(json.dumps(messages)), "tools": [t["function"]["name"] for t in tools or []]})
        t = self.turns.pop(0) if self.turns else "done"
        if isinstance(t, str) or tools is None:
            return {"content": t if isinstance(t, str) else "final answer", "tool_calls": []}
        calls = t if isinstance(t, list) else [t]
        return {"content": "", "tool_calls": [{"id": f"c{i}", "type": "function",
                                               "function": {"name": c["call"], "arguments": json.dumps(c.get("args", {}))}}
                                              for i, c in enumerate(calls)]}


def _run(kind, history, state, llm):
    async def go():
        r = assistant.start(kind, history, state, llm=llm)
        await r["task"]
        return r
    return asyncio.run(go())


def _user(text, images=None):
    return [{"role": "user", "content": text, "images": images or []}]


# ---------------------------------------------------------------- the loop
def test_data_prep_assistant_adds_sources_and_sets_options():
    llm = Scripted([{"call": "add_sources", "args": {"sites": [{"url": "example.org/docs", "depth": 1, "max_pages": 40}],
                                                     "hf_datasets": [{"name": "wikimedia/wikipedia", "config": "20231101.hu"}]}},
                    {"call": "set_options", "args": {"chat": {"style": "detailed", "pairs": 4}}},
                    "Added two sources and asked for detailed answers."])
    r = _run("dataprep", _user("find sources"), dataprep.default_spec(), llm)
    assert r["error"] is None and r["reply"].startswith("Added two sources")
    assert [a["label"].split(":")[0] for a in r["actions"]] == ["Added sources", "Changed"]
    urls = r["actions"][0]["patch"]["sources"]["urls"]
    assert urls == [{"url": "https://example.org/docs", "depth": 1, "max_pages": 40}]
    assert r["actions"][0]["patch"]["sources"]["hf_list"][0]["config"] == "20231101.hu"
    assert r["actions"][1]["patch"] == {"chat": {"style": "detailed", "pairs": 4}}
    assert "web_search" in llm.seen[0]["tools"] and "check_site" in llm.seen[0]["tools"]


def test_invalid_options_are_refused_and_not_applied():
    llm = Scripted([{"call": "set_options", "args": {"type": "nonsense"}}, "ok"])
    r = _run("dataprep", _user("x"), dataprep.default_spec(), llm)
    assert r["actions"] == [] and "Unknown training type" in llm.seen[1]["messages"][-1]["content"]


def test_adapt_assistant_changes_settings_and_reads_them_back(monkeypatch):
    monkeypatch.setattr(train, "gpu_info", lambda: {"name": "Test GPU", "vram_gb": 8})
    llm = Scripted([{"call": "set_settings", "args": {"settings": {"method": "qlora", "base_model": "Qwen/Qwen3-1.7B",
                                                                   "lora_r": 8, "not_a_field": 1}}},
                    {"call": "get_settings"}, "Set up QLoRA."])
    r = _run("adapt", _user("set it up"), adapt.defaults("lora"), llm)
    patch = r["actions"][0]["patch"]
    assert patch["method"] == "qlora" and patch["lora_r"] == 8 and patch["params_b"] == 1.7 and "not_a_field" not in patch
    back = json.loads(llm.seen[2]["messages"][-1]["content"])
    assert back["settings"]["lora_r"] == 8 and back["vram_estimate_gb"] > 0


def test_search_models_keeps_what_fits_the_gpu(monkeypatch):
    monkeypatch.setattr(train, "gpu_info", lambda: {"vram_gb": 6})
    seen = {}

    async def fake(q, sort, pmin, pmax, since, family, license, chat, limit, official):
        seen.update(pmax=pmax, official=official)
        return [{"id": "Qwen/Qwen3-1.7B", "params_b": 2.03, "released": "2025-04-27", "downloads": 1}]
    monkeypatch.setattr(adapt, "search", fake)
    llm = Scripted([{"call": "search_models", "args": {"query": "qwen3", "sort": "new"}}, "ok"])
    _run("adapt", _user("newest qwen"), adapt.defaults("qlora"), llm)
    res = json.loads(llm.seen[1]["messages"][-1]["content"])
    assert 2.5 < seen["pmax"] < 4.5 and seen["official"] is True  # the cap from the VRAM estimate; official by default
    assert res["results"][0]["fits"] is True and res["search"]["largest_model_that_fits_b"] == seen["pmax"]


def test_the_same_call_twice_is_not_run_again():
    calls = []

    async def counting(run, query, max_results=8):
        calls.append(query)
        return "results"
    assistant.COMMON["web_search"] = (counting,) + assistant.COMMON["web_search"][1:]
    try:
        llm = Scripted([{"call": "web_search", "args": {"query": "heat pump"}}, {"call": "web_search", "args": {"query": "heat pump"}}, "done"])
        r = _run("dataprep", _user("search"), dataprep.default_spec(), llm)
    finally:
        from flintbox.assistant import t_web_search
        assistant.COMMON["web_search"] = (t_web_search,) + assistant.COMMON["web_search"][1:]
    assert calls == ["heat pump"] and "already ran exactly this" in llm.seen[2]["messages"][-1]["content"]
    assert r["reply"] == "done"


def test_it_always_ends_with_an_answer(monkeypatch):
    monkeypatch.setattr(assistant, "MAX_STEPS", 4)
    llm = Scripted([{"call": "get_setup"}] * 10)
    r = _run("dataprep", _user("loop forever"), dataprep.default_spec(), llm)
    assert r["reply"] == "final answer" and llm.seen[-1]["tools"] == []  # the last turn gets no tools
    assert "no more tools now" in json.dumps(llm.seen[-1]["messages"][-1])


def test_images_reach_the_model_only_with_the_last_message():
    img = "data:image/png;base64,iVBORw0KGgo="
    hist = [{"role": "user", "content": "first", "images": [img]}, {"role": "assistant", "content": "seen"},
            {"role": "user", "content": "what is this?", "images": [img, "javascript:alert(1)"]}]
    msgs = assistant._messages(hist)
    assert msgs[0]["content"].endswith("[1 image(s) attached earlier]")
    last = msgs[-1]["content"]
    assert last[0] == {"type": "text", "text": "what is this?"} and [p["image_url"]["url"] for p in last[1:]] == [img]


def test_size_advice_does_the_time_arithmetic(monkeypatch):
    monkeypatch.setattr(builder, "hardware", lambda: {"detected": {"name": "GPU", "vram_gb": 6, "ram_gb": 32, "tflops": 22}})
    d = builder.default_design()

    async def go():
        return json.loads(await assistant.de_size_advice({"state": {**d, "hw": {}}}, hours_budget=8))
    out = asyncio.run(go())
    for r in out["presets"]:
        assert r["fits_in_budget_with_recommended_tokens"] == (r["hours"] <= 8)
        assert r["tokens_reachable_in_budget"] == int(8 * 3600 * r["tokens_per_s"])
    assert out["budget_hours"] == 8 and "note" in out


def test_design_changes_are_validated():
    d = builder.default_design()
    llm = Scripted([{"call": "set_design", "args": {"changes": {"start": "nonsense"}}},
                    {"call": "set_design", "args": {"changes": {"name": "night-model", "data": {"folder": "D:/x", "evil": 1}}}}, "ok"])
    r = _run("design", _user("x"), {**d, "hw": {}}, llm)
    assert "Not changed" in llm.seen[1]["messages"][-1]["content"]
    assert r["actions"][0]["patch"] == {"name": "night-model", "data": {"folder": "D:/x"}}


def test_paused_while_training():
    job = train.Job("train", {"name": "busy"})
    train.JOBS_LIVE[job.id] = job
    try:
        with pytest.raises(RuntimeError, match="paused while a model is training"):
            assistant.start("adapt", _user("x"), {}, llm=Scripted(["x"]))
    finally:
        job.status = "done"
        train.JOBS_LIVE.pop(job.id, None)


def test_needs_a_question_and_a_known_kind():
    with pytest.raises(RuntimeError, match="Ask something"):
        assistant.start("dataprep", [], {})
    with pytest.raises(RuntimeError, match="Unknown assistant"):
        assistant.start("chat", _user("x"), {})


# ---------------------------------------------------------------- web access
@pytest.mark.parametrize("url", ["http://localhost:7860/api/config", "http://127.0.0.1:7905/", "http://192.168.1.10/",
                                 "http://10.0.0.5/x", "http://[::1]/", "http://printer.local/", "http://169.254.169.254/latest"])
def test_local_and_private_addresses_are_never_read(url):
    with pytest.raises(RuntimeError, match="public internet"):
        assistant._public(url)


def test_a_url_without_scheme_gets_https(monkeypatch):
    monkeypatch.setattr(assistant.socket, "getaddrinfo", lambda h, p: [(0, 0, 0, "", ("93.184.215.14", 0))])
    assert assistant._public("example.org/page") == "https://example.org/page"


def test_api(tmp_path):
    from fastapi.testclient import TestClient

    from flintbox import apps
    from flintbox.server import app
    before = apps.APP
    apps.set_app("dataprep")
    try:
        with TestClient(app, base_url="http://127.0.0.1", headers=auth.headers()) as c:
            assert c.post("/api/assistant/nope", json={"history": _user("x")}).status_code == 400
            assert c.post("/api/assistant/dataprep", json={"history": []}).status_code == 400
            assert c.get("/api/assistant/run/doesnotexist").status_code == 404
            assert c.post("/api/builder/assist", json={}).status_code in (404, 405)  # replaced by the assistants
    finally:
        apps.set_app(before)
