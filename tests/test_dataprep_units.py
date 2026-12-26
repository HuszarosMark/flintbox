"""Flintbox Data Prep – unit tests of the pieces: splitting and sampling, the source lists, the model wrapper (cache,
errors, verdicts), stopping, folder rules and the web crawl against a fake site. No GPU, no network, no real model."""
import asyncio
import json

import httpx
import pytest

from flintbox import dataprep, rag, train

PARA = "Solar panels turn sunlight into electricity with photovoltaic cells made of silicon. "


def _job():
    return train.Job("dataprep", {"name": "unit"})


class Model:
    """A fake LLM: a function of (system, user) gives the answer; it can also raise."""
    model = "unit-model"

    def __init__(self, answer):
        self.answer, self.calls = answer, 0

    async def complete(self, messages, temperature=0.6, max_tokens=4096, extra=None, **kw):
        self.calls += 1
        a = self.answer(messages[0]["content"], messages[-1]["content"])
        if isinstance(a, Exception):
            raise a
        return {"content": a}


# ---------------------------------------------------------------- splitting and sampling
def test_pieces_keep_paragraphs_together_and_respect_the_size():
    text = "\n\n".join(PARA * 3 for _ in range(10))
    out = dataprep._pieces(text, 1000)
    assert len(out) > 1 and all(len(p) <= 1000 for p in out)
    assert "".join(out).replace("\n", "").replace(" ", "") == text.replace("\n", "").replace(" ", "")


def test_a_giant_paragraph_is_cut_at_a_sentence_end():
    out = dataprep._pieces(PARA * 100, 1000)
    assert all(len(p) <= 1000 for p in out) and all(p.endswith(".") for p in out[:-1])


def test_pieces_of_empty_text():
    assert dataprep._pieces("") == [] and dataprep._pieces("\n\n\n") == []


def test_sample_spreads_evenly_and_zero_means_all():
    items = list(range(100))
    assert dataprep._sample(items, 0) == items and dataprep._sample(items, 200) == items
    s = dataprep._sample(items, 10)
    assert len(s) == 10 and s[0] == 0 and s[-1] >= 90


# ---------------------------------------------------------------- source lists and options
def test_hf_list_defaults_and_skips_unused():
    out = dataprep.hf_list(["roneneldan/TinyStories", {"name": "x/y", "use": False}, {"name": "a/b", "weight": 0},
                            {"config": "no name"}])
    assert out[0] == {"name": "roneneldan/TinyStories", "config": "", "split": "", "field": "text", "weight": 1.0}
    assert [d["name"] for d in out] == ["roneneldan/TinyStories", "a/b"] and out[1]["weight"] == 0.0


def test_quality_options_are_sanitised():
    q = dataprep.quality_opts({"llm": "everything", "min_chars": -5, "rules": 0})
    assert q == {"rules": False, "dedupe": True, "min_chars": 0, "llm": "off"}


def test_urls_keep_depth_and_page_limits():
    out = dataprep.urls([{"url": "http://a.org/x", "depth": "2", "max_pages": "0"}, {"url": "a.org/y", "depth": "deep"}])
    assert out == [{"url": "http://a.org/x", "depth": 2, "max_pages": 500}, {"url": "https://a.org/y", "depth": -1, "max_pages": 500}]


def test_validate_rejects_a_bad_address():
    with pytest.raises(RuntimeError, match="Not a web address"):
        dataprep.validate({"sources": {"urls": [{"url": "https:// spaces in it"}]}})


def test_default_folder_uses_a_safe_name():
    d = dataprep.folder(dataprep.validate({"name": "my data: v2/../x"}))
    assert d.parent == dataprep.HOME / "folders" and "/" not in d.name and ".." not in d.name


# ---------------------------------------------------------------- the model wrapper
def test_cleaning_keeps_the_rule_text_when_the_model_chats_or_fails(run, tmp_path):
    m = dataprep._Model(tmp_path, _job(), Model(lambda s, u: "Here is the cleaned text: " + u * 3))
    assert run(m.piece("t", "w", PARA)) == PARA and m.stats["fallback"] == 1
    m2 = dataprep._Model(tmp_path / "b", _job(), Model(lambda s, u: RuntimeError("server down")))
    assert run(m2.piece("t", "w", PARA)) == PARA and m2.stats["errors"] == 1


def test_cleaning_none_drops_the_piece_and_answers_are_cached(run, tmp_path):
    llm = Model(lambda s, u: "NONE")
    m = dataprep._Model(tmp_path, _job(), llm)
    assert run(m.piece("t", "w", "Home | Login | Contact")) is None
    assert run(m.piece("t", "w", "Home | Login | Contact")) is None
    assert llm.calls == 1 and m.stats["cached"] == 1 and m.stats["none"] == 2


def test_a_different_model_does_not_reuse_the_cache(run, tmp_path):
    a = Model(lambda s, u: "clean")
    run(dataprep._Model(tmp_path, _job(), a).piece("t", "w", PARA))
    b = Model(lambda s, u: "clean")
    b.model = "other-model"
    run(dataprep._Model(tmp_path, _job(), b).piece("t", "w", PARA))
    assert a.calls == 1 and b.calls == 1


def test_pairs_ask_again_once_when_the_answer_is_not_json(run, tmp_path):
    answers = iter(["Sure, here are some questions about solar panels.",
                    '[{"question": "How do solar panels make electricity?", "answer": "With cells."}]'])
    llm = Model(lambda s, u: next(answers))
    got = run(dataprep._Model(tmp_path, _job(), llm).pairs("t", "w", PARA, 2, "short"))
    assert llm.calls == 2 and got == [{"q": "How do solar panels make electricity?", "a": "With cells."}]


class Cut(Model):
    """Answers, but says the answer was cut off by the length limit."""
    async def complete(self, messages, **kw):
        self.calls += 1
        return {"content": "The heat pump moves warmth and", "finish_reason": "length"}


def test_a_cut_off_answer_is_not_saved_as_a_cleaned_piece(run, tmp_path):
    llm = Cut(None)
    m = dataprep._Model(tmp_path, _job(), llm)
    assert run(m.piece("t", "w", PARA)) == PARA  # the rule-cleaned text stays
    assert m.stats["cut"] == 1 and m.stats["errors"] == 1 and m.stats["fallback"] == 1
    assert not list((tmp_path).glob("clean-*.txt"))  # nothing cached from the broken answer


def test_a_cut_off_example_list_gives_no_examples(run, tmp_path):
    assert run(dataprep._Model(tmp_path, _job(), Cut(None)).pairs("t", "w", PARA, 2, "short")) == []


def test_an_empty_array_is_not_asked_again(run, tmp_path):
    llm = Model(lambda s, u: "[]")
    assert run(dataprep._Model(tmp_path, _job(), llm).pairs("t", "w", PARA, 2, "short")) == [] and llm.calls == 1


def test_the_style_reaches_the_instruction(run, tmp_path):
    seen = []
    llm = Model(lambda s, u: seen.append(s) or "[]")
    run(dataprep._Model(tmp_path, _job(), llm).pairs("t", "w", PARA, 4, "detailed"))
    assert "Write 4 question-answer pairs" in seen[0] and dataprep.STYLES["detailed"] in seen[0]


@pytest.mark.parametrize("answer,verdict", [
    ('{"verdict": "worse", "reason": "wrong year"}', "worse"),
    ('{"verdict": "equal", "reason": "fine"}', "equal"),
    ("The candidate is worse because it misses the year.", "worse"),
    ("I cannot tell.", "equal"),
    (RuntimeError("timeout"), "equal"),
])
def test_judge_verdicts(run, tmp_path, answer, verdict):
    m = dataprep._Model(tmp_path, _job(), Model(lambda s, u: answer))
    assert run(m.judge(PARA, "When?", "Some time.")) == verdict


def test_a_stopped_job_makes_no_more_model_calls(run, tmp_path):
    llm = Model(lambda s, u: "clean")
    job = _job()
    job.status = "stopped"
    m = dataprep._Model(tmp_path, job, llm)
    assert run(m.piece("t", "w", PARA)) == PARA and run(m.pairs("t", "w", PARA, 2, "short")) == []
    assert llm.calls == 0


def test_check_model_names_the_model_when_it_does_not_answer(run):
    with pytest.raises(RuntimeError, match="unit-model"):
        run(dataprep.check_model(Model(lambda s, u: ConnectionError("refused"))))


# ---------------------------------------------------------------- folder rules
def _text_folder(run, tmp_path, name="f"):
    src = tmp_path / f"src-{name}"
    src.mkdir()
    (src / "a.txt").write_text(PARA * 25, encoding="utf-8")
    out = tmp_path / name
    spec = {"name": name, "type": "continued", "out_dir": str(out), "sources": {"files": [str(src)]},
            "quality": {"llm": "off", "min_chars": 50}}
    run(dataprep.prepare(spec, out, _job()))
    return out, spec


def test_a_stopped_preparation_leaves_an_unfinished_manifest(run, tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.txt").write_text(PARA * 10, encoding="utf-8")
    job = _job()
    job.status = "stopped"
    out = tmp_path / "stopped"
    man = run(dataprep.prepare({"type": "continued", "sources": {"files": [str(src)]}}, out, job))
    assert not man["complete"] and dataprep.read_manifest(out)["complete"] is False
    assert dataprep.list_folders() == [] or all(f["dir"] != str(out) for f in dataprep.list_folders())


def test_preparing_again_in_another_format_removes_the_old_examples(run, tmp_path):
    out, spec = _text_folder(run, tmp_path)
    (out / "chat").mkdir()
    (out / "chat" / "train.jsonl").write_text('{"messages": []}\n', encoding="utf-8")
    run(dataprep.prepare(spec, out, _job()))
    assert not (out / "chat" / "train.jsonl").exists()


def test_preview_shortens_long_texts_and_stays_in_the_folder(run, tmp_path):
    out, _ = _text_folder(run, tmp_path)
    m = json.loads((out / dataprep.MANIFEST).read_text(encoding="utf-8"))
    m["files"]["text"].append("../../outside.jsonl")
    (out / dataprep.MANIFEST).write_text(json.dumps(m), encoding="utf-8")
    (tmp_path / "outside.jsonl").write_text('{"text": "secret"}\n', encoding="utf-8")
    p = dataprep.preview(str(out))
    assert list(p) == ["text/local.jsonl"] and p["text/local.jsonl"][0]["text"].endswith(" …")


def test_an_unfinished_folder_is_refused(run, tmp_path):
    out, _ = _text_folder(run, tmp_path)
    m = json.loads((out / dataprep.MANIFEST).read_text(encoding="utf-8"))
    (out / dataprep.MANIFEST).write_text(json.dumps({**m, "complete": False}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="not finished"):
        dataprep.inspect(str(out))
    assert not any(f["dir"] == str(out) for f in dataprep.list_folders())


def test_a_deleted_folder_drops_out_of_the_list(run, tmp_path):
    import shutil
    out, _ = _text_folder(run, tmp_path, "gone")
    assert any(f["dir"] == str(out) for f in dataprep.list_folders("pretrain"))
    assert not any(f["dir"] == str(out) for f in dataprep.list_folders("qlora"))  # text cannot train QLoRA
    shutil.rmtree(out)
    assert not any(f["dir"] == str(out) for f in dataprep.list_folders())


def test_only_one_preparation_at_a_time(run, tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.txt").write_text(PARA * 10, encoding="utf-8")
    spec = {"type": "continued", "sources": {"files": [str(src)]}, "quality": {"llm": "off"}}

    async def two():
        j = dataprep.start({**spec, "out_dir": str(tmp_path / "one")})
        try:
            with pytest.raises(RuntimeError, match="already being prepared"):
                dataprep.start({**spec, "out_dir": str(tmp_path / "two")})
            assert dataprep.status({**spec, "out_dir": str(tmp_path / "one")})["running"] == j.id
        finally:
            await j.task
        return j
    j = run(two())
    assert j.status == "done" and (tmp_path / "one" / dataprep.MANIFEST).exists()


def test_a_failed_run_keeps_the_error(run, tmp_path):
    async def go():
        j = dataprep.start({"type": "qlora", "out_dir": str(tmp_path / "empty"),
                            "sources": {"files": [str(tmp_path / "missing")]}, "quality": {"llm": "off"}})
        await j.task
        return j
    orig = dataprep._llm
    dataprep._llm = lambda choice=None: Model(lambda s, u: "OK")
    try:
        j = run(go())
    finally:
        dataprep._llm = orig
    assert j.status == "failed" and "No text was left" in j.cfg["error"]


# ---------------------------------------------------------------- the web crawl against a fake site
MENU = "Home\nProducts\nAbout us\nContact"


def _site(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path == "/robots.txt":
        return httpx.Response(200, text="User-agent: *\nDisallow: /private/\n")
    if path.startswith("/sitemap"):
        return httpx.Response(404)
    if path == "/blocked":
        return httpx.Response(403, text="no bots")
    pages = {"/docs/": ["/docs/a", "/docs/b", "/docs/c", "/blocked", "/private/x", "https://other.org/docs/"],
             "/docs/a": [], "/docs/b": [], "/docs/c": []}
    if path not in pages:
        return httpx.Response(404)
    links = "".join(f'<a href="{u}">link</a>' for u in pages[path])
    body = f"<p>{path} – " + (PARA + f"Page {path} has its own facts number {len(path) * 7}. ") * 4 + "</p>"
    html = f"<html><head><title>Page {path}</title></head><body><nav>{MENU.replace(chr(10), '<br>')}</nav>{body}{links}</body></html>"
    return httpx.Response(200, html=html)


@pytest.fixture
def fake_site(monkeypatch):
    real = httpx.AsyncClient

    def client(*a, **kw):
        kw["transport"] = httpx.MockTransport(_site)
        return real(*a, **kw)
    monkeypatch.setattr(rag.httpx, "AsyncClient", client)


def test_crawl_counts_what_it_could_not_download(run, fake_site):
    async def go(start, depth):
        st = {}
        pages = [u async for u, _t, _x in rag.crawl(start, depth=depth, max_pages=10, stats=st)]
        return pages, st
    pages, st = run(go("https://site.test/docs/", -1))
    assert sorted(pages) == ["https://site.test/docs/", "https://site.test/docs/a", "https://site.test/docs/b",
                             "https://site.test/docs/c"]
    assert st == {}  # /blocked and /private are outside /docs/, other.org is another site
    pages, st = run(go("https://site.test/blocked", 0))
    assert pages == [] and st == {"HTTP 403": 1}


def test_a_web_source_end_to_end(run, fake_site, tmp_path):
    out = tmp_path / "web"
    spec = {"name": "web", "type": "continued", "out_dir": str(out), "quality": {"llm": "off", "min_chars": 100},
            "sources": {"urls": ["https://site.test/docs/", {"url": "https://site.test/blocked", "depth": 0}]}}
    job = _job()
    man = run(dataprep.prepare(spec, out, job))
    rows = [json.loads(x) for x in (out / "text" / "web.jsonl").read_text(encoding="utf-8").splitlines()]
    assert man["sources"]["web"]["pages"] == 4 and len(rows) == 4
    assert all("Products" not in r["text"] for r in rows)  # the menu repeated on every page is gone
    assert len((out / "raw" / "web.jsonl").read_text(encoding="utf-8").splitlines()) == 4
    log = job.log.read_text(encoding="utf-8")
    assert "HTTP 403 ×1" in log and "refuses automated downloads" in log


def test_web_cleaning_runs_two_model_calls_at_a_time(run, fake_site, tmp_path):
    live = {"now": 0, "max": 0}

    class Slow(Model):
        async def complete(self, messages, **kw):
            live["now"] += 1
            live["max"] = max(live["max"], live["now"])
            await asyncio.sleep(0.02)
            live["now"] -= 1
            return {"content": messages[-1]["content"].split("---\n", 1)[-1] if messages[0]["role"] == "system" else "OK"}
    out = tmp_path / "web-llm"
    spec = {"type": "continued", "out_dir": str(out), "quality": {"llm": "web", "min_chars": 100},
            "sources": {"urls": ["https://site.test/docs/"]}}
    man = run(dataprep.prepare(spec, out, _job(), llm=Slow(None)))
    assert man["complete"] and man["llm"]["calls"] == 4 and live["max"] == dataprep.LLM_CONC
    live["max"] = 0
    spec |= {"out_dir": str(tmp_path / "web-fast"), "model": {"parallel": 8}}
    man = run(dataprep.prepare(spec, tmp_path / "web-fast", _job(), llm=Slow(None)))
    assert man["complete"] and live["max"] == 4  # all four pages at once


def test_a_model_that_stops_answering_stops_the_run(run, tmp_path):
    for i in range(12):
        (tmp_path / f"d{i}.txt").write_text(f"Document {i}. " + PARA * 2, encoding="utf-8")
    llm = Model(lambda s, u: "OK" if u == "Answer with OK." else ConnectionError("connection refused"))  # dies after the start
    out = tmp_path / "out"
    spec = {"type": "continued", "out_dir": str(out), "sources": {"files": [str(tmp_path)]},
            "quality": {"llm": "all", "min_chars": 100}}
    with pytest.raises(RuntimeError, match="stopped answering"):
        run(dataprep.prepare(spec, out, _job(), llm=llm))
    assert llm.calls <= 1 + 5 + 2 * dataprep.LLM_CONC  # given up, not asked for every piece
    assert not dataprep.read_manifest(out)["complete"]
    assert not list((out / "cache" / "llm").glob("clean-*"))  # failed pieces are tried again next time


def test_cut_off_answers_do_not_give_the_model_up(run, tmp_path):
    m = dataprep._Model(tmp_path, _job(), Cut(None))
    for _ in range(10):
        run(m.piece("t", "w", PARA))
    assert m.broken == "" and m.stats["cut"] == 10


@pytest.fixture
def rented(monkeypatch):
    prov = {"id": "gpu", "name": "Rented GPU", "base_url": "https://gpu.example.com/v1"}
    monkeypatch.setattr(dataprep, "_provider", lambda choice=None: (prov, "big-model"))
    return prov


def test_own_files_do_not_go_to_another_computer_unless_allowed(rented, tmp_path):
    files = {"type": "qlora", "sources": {"files": [str(tmp_path)]}}
    assert "Rented GPU" in dataprep.privacy(files)
    assert dataprep.privacy(files | {"model": {"send_private": True}}) == ""
    assert dataprep.privacy({"type": "qlora", "sources": {"urls": ["https://example.com/"]}}) == ""  # public anyway
    assert dataprep.privacy({"type": "continued", "sources": {"files": [str(tmp_path)]}, "quality": {"llm": "off"}}) == ""
    assert dataprep.privacy({"type": "continued", "sources": {"rag": ["kb"]}, "quality": {"llm": "all"}})
    with pytest.raises(RuntimeError, match="another computer"):
        dataprep.start(files | {"out_dir": str(tmp_path / "out")})
    rented["base_url"] = "http://127.0.0.1:8080/v1"
    assert dataprep.privacy(files) == ""


def test_model_choice_is_cleaned_and_clamped():
    assert dataprep.validate({})["model"] == {"provider": "", "model": "", "parallel": dataprep.LLM_CONC, "send_private": False,
                                              "price_hour": 0.0}
    assert dataprep.model_opts({"price_hour": "2.689"})["price_hour"] == 2.69
    assert dataprep.model_opts({"price_hour": -5})["price_hour"] == 0
    assert dataprep.model_opts({"parallel": 500})["parallel"] == dataprep.MAX_CONC
    assert dataprep.model_opts({"parallel": "x"})["parallel"] == dataprep.LLM_CONC
    assert dataprep.model_opts({"parallel": 0, "provider": " a ", "model": "m"}) == {
        "provider": "a", "model": "m", "parallel": dataprep.LLM_CONC, "send_private": False, "price_hour": 0.0}
    assert dataprep.model_opts({"parallel": -3})["parallel"] == 1


def test_a_missing_connection_is_named(monkeypatch):
    monkeypatch.setattr(dataprep, "_llm", dataprep._llm)
    with pytest.raises(RuntimeError, match="no-such"):
        dataprep._llm({"provider": "no-such"})
