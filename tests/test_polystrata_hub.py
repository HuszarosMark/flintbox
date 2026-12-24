"""Models beyond PolyStrata's own list: recognizing a file from its header, searching, downloading and using one's own.
No network and no GPU: Hugging Face and PolyStrata's setup are stand-ins."""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import struct
import zipfile
from pathlib import Path

import httpx
import pytest

from flintbox import engine, hub, insight, polystrata, polystrata_hub, tasks
from tests.test_polystrata import NEWER, PC, install, poly, source_zip  # noqa: F401 - poly is a fixture

QWEN4 = {"general.architecture": "qwen4exp", "qwen4exp.block_count": 41, "qwen4exp.embedding_length": 2048,
         "qwen4exp.expert_count": 256, "qwen4exp.nextn_predict_layers": 1}
TYPE = {name: i for i, (name, _) in insight.GGML.items()}
EXPERTS = {"per_layer_token_embd.weight": "IQ4_NL", "blk.0.ffn_gate_exps.weight": "Q4_K", "blk.0.ffn_up_exps.weight": "Q4_K",
           "blk.0.ffn_down_exps.weight": "Q6_K"}


def gguf(meta: dict = QWEN4, tensors: dict = EXPERTS, late: dict | None = None) -> bytes:
    """The header of a GGUF. late: what comes after the vocabulary."""
    text = lambda s: struct.pack("<Q", len(s)) + s.encode()
    kv = lambda k, v: text(k) + (struct.pack("<I", 8) + text(v) if isinstance(v, str) else struct.pack("<II", 4, v))
    pairs = [*meta.items(), ("tokenizer.ggml.model", "gpt2"), *(late or {}).items()]
    out = b"GGUF" + struct.pack("<IQQ", 3, len(tensors), len(pairs)) + b"".join(kv(k, v) for k, v in pairs)
    for name, t in tensors.items():
        out += text(name) + struct.pack("<IQQQIQ", 3, 2048, 512, 256, TYPE[t], 0)
    return out + b"\0" * 64


def entry(path: str, gb: float = 0, data: bytes = b"") -> dict:
    size = len(data) if data else int(gb * 1e9)
    return {"type": "file", "path": path, "size": size, "lfs": {"oid": hashlib.sha256(data).hexdigest(), "size": size}}


# ------------------------------------------------------------------ what a file is
def test_the_families_match_polystratas():
    from flintbox.polystrata_catalog import MODELS
    assert set(polystrata_hub.GEOMETRY.values()) <= set(MODELS)


@pytest.mark.parametrize("change, late, family, why", [
    ({}, {}, "qwen4", ""),
    ({"qwen4exp.block_count": 40, "qwen4exp.nextn_predict_layers": 0}, {}, "qwen4", ""),  # without a draft layer
    ({"qwen4exp.block_count": 48}, {}, "", "48 layers"),  # the same architecture, another model
    ({"qwen4exp.expert_count": 128}, {}, "", "128 experts"),
    ({"qwen4exp.expert_count": 0}, {}, "", "not a mixture-of-experts"),
    ({"qwen4exp.nextn_predict_layers": 0}, {"qwen4exp.nextn_predict_layers": 1}, "qwen4", ""),  # written after the vocabulary
])
def test_a_model_is_recognized_from_its_header(tmp_path, change, late, family, why):
    (tmp_path / "m.gguf").write_bytes(gguf({**QWEN4, **change}, late=late))
    got = polystrata_hub._with([insight.Source(path=str(tmp_path / "m.gguf"))], lambda s: polystrata_hub.classify(polystrata_hub.metadata(s[0])))
    assert got["family"] == family and why in got["why"]


@pytest.mark.parametrize("change, why", [
    ({"blk.0.ffn_up_exps.weight": "Q5_K"}, "two formats"), ({"blk.0.ffn_down_exps.weight": "BF16"}, "not quantized"),
    ({"per_layer_token_embd.weight": None}, "n-gram table")])
def test_what_the_engine_refuses_is_known_before_the_download(tmp_path, change, why):
    tensors = {k: v for k, v in {**EXPERTS, **change}.items() if v}
    (tmp_path / "m.gguf").write_bytes(gguf(tensors=tensors))
    with pytest.raises(ValueError, match=why):
        polystrata_hub.local(str(tmp_path / "m.gguf"))


def test_small_helper_values_beside_the_experts_do_not_count(tmp_path):
    """Gemma 4 and Inkling 2 have a few unquantized numbers named like experts."""
    (tmp_path / "m.gguf").write_bytes(gguf(tensors={**EXPERTS, "blk.0.ffn_down_exps.scale": "F32", "blk.0.ffn_gate_up_exps.scale": "F32"}))
    assert polystrata_hub.local(str(tmp_path / "m.gguf"))["family"] == "qwen4"


def test_a_file_of_ones_own_is_checked(tmp_path):
    first, second = (tmp_path / f"My-Q4_K_M-0000{i}-of-00002.gguf" for i in (1, 2))
    first.write_bytes(gguf(tensors={}))
    with pytest.raises(ValueError, match="part of this model is missing"):
        polystrata_hub.local(str(first))
    second.write_bytes(gguf({"split.no": 1}))
    got = polystrata_hub.local(f'"{second}"')  # any part will do, also as Explorer copies it
    assert (got["path"], got["name"], got["family"]) == (str(first), "My-Q4_K_M", "qwen4") and got["arena_gb"] > 0
    assert polystrata_hub.setup_path(str(first)) == str(tmp_path)  # setup reads every part of a folder, only one of a file
    (tmp_path / "Other-Q4_K_M.gguf").write_bytes(gguf())
    assert polystrata_hub.setup_path(str(first)) == str(first)
    (tmp_path / "broken.gguf").write_bytes(b"GGUF\1")
    (tmp_path / "mmproj-BF16.gguf").write_bytes(b"x")
    for bad in ("relative.gguf", r"\\server\share\m.gguf", str(tmp_path / "gone.gguf"), str(tmp_path / "broken.gguf"),
                str(tmp_path / "mmproj-BF16.gguf"), str(tmp_path)):
        with pytest.raises(ValueError):
            polystrata_hub.local(bad)


# ------------------------------------------------------------------ repositories
def test_the_models_of_a_repository():
    vs = polystrata_hub.variants([
        entry("UD-Q4_K_M/M-UD-Q4_K_M-00002-of-00002.gguf", 11.5), entry("UD-Q4_K_M/M-UD-Q4_K_M-00001-of-00002.gguf", 23.7),
        entry("Q5_K_M/model.gguf", 40), entry("M-MTP-Preserved-Q3_K_M.gguf", 17), entry("M-BF16.gguf", 113), entry("mmproj-BF16.gguf", 0.9),
        entry("MTP/mtp-M-Q8_0.gguf", 4), entry("mtp-M-Q8_0.gguf", 4), entry("M-imatrix.gguf", 5), entry("README.md", 0)])
    assert [(v["quant"], round(v["gb"], 1), len(v["files"])) for v in vs] == [("Q3_K_M", 17, 1), ("UD-Q4_K_M", 35.2, 2), ("Q5_K_M", 40, 1)]
    assert vs[1]["files"][0].endswith("00001-of-00002.gguf")


def test_sizes_that_polystrata_does_not_list_can_be_chosen():
    more = {"qwen4": [{"name": "UD-Q4_K_M/x", "quant": "UD-Q4_K_M", "files": [], "gb": 35.2, "repo": "unsloth/Qwen4-35B-A3B-GGUF"}]}
    plain, cat = polystrata.recommend(PC), polystrata.recommend(PC, more=more)
    a, b = (next(f for f in c if f["family"] == "qwen4") for c in (plain, cat))
    assert a["sizes"][0] == b["sizes"][0] and len(b["sizes"]) == len(a["sizes"]) + 1  # the suggestion stays a tested one
    new = next(s for s in b["sizes"] if s["model"] == "UD-Q4_K_M")
    assert new["ref"] == "hf:unsloth/Qwen4-35B-A3B-GGUF:UD-Q4_K_M/x"
    assert abs(new["arena_gb"] - 20.7) < 0.5  # what its header says
    by = {s["model"]: s["tps"] for s in b["sizes"]}
    assert by["UD-IQ4_XS"] >= new["tps"] >= by["UD-Q4_K_XL"] > 0


@pytest.fixture
def hf(poly, monkeypatch):  # noqa: F811
    """Hugging Face with one repository of a fine-tune, whose model is in two parts, and one that is no such model."""
    one, two = gguf({**QWEN4, "qwen4exp.block_count": 40, "qwen4exp.nextn_predict_layers": 0}, {}), gguf({"split.no": 1}, {
        n.replace("blk.0.", f"blk.{i}."): t for i in range(40) for n, t in EXPERTS.items()})  # 21 GB of experts, as far as the header says
    files = {"tuner/Fine-GGUF": {"Q4_K_M/Fine-Q4_K_M-00001-of-00002.gguf": one, "Q4_K_M/Fine-Q4_K_M-00002-of-00002.gguf": two,
                                 "mmproj-F16.gguf": b"eyes", "mtp-Fine-Q8_0.gguf": b"draft-q8", "mtp-Fine-Q4_K_M.gguf": b"draft-q4"},
             "else/Dense-GGUF": {"Dense-Q4_K_M.gguf": gguf({"general.architecture": "llama"}, {})}}
    state = {"files": files, "got": [], "damaged": ""}

    def answer(req):
        path = req.url.path.lstrip("/")
        if path == "api/models":
            state["query"] = dict(req.url.params)
            return httpx.Response(200, json=[{"id": r, "downloads": 5} for r in files])
        repo = next((r for r in files if r in path), "")
        if not repo:
            return httpx.Response(404)
        if path.startswith("api/"):
            return httpx.Response(200, json=[entry(p, data=d) for p, d in files[repo].items()])
        name = path.split("/resolve/main/")[1]
        state["got"].append(name)
        data = files[repo][name]
        return httpx.Response(200, content=data if name != state["damaged"] else data[:-1] + b"!")

    before = polystrata.httpx.AsyncClient  # serves GitHub
    real = httpx.Client
    pick = lambda **kw: _Either(before(**kw), answer)
    monkeypatch.setattr(httpx, "AsyncClient", pick)
    monkeypatch.setattr(insight.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(answer), **kw))
    real_variants = polystrata_hub.variants
    monkeypatch.setattr(polystrata_hub, "variants", lambda fs: real_variants([{**f, "lfs": {**f["lfs"], "size": f["size"] + 2 * 10**10}} for f in fs]))
    monkeypatch.setattr(polystrata, "catalog", lambda h=None: polystrata.BUILT_IN)  # the stand-in release knows no Qwen4
    hub._tree_cache.clear()
    polystrata_hub._checked.clear()
    yield state
    hub._tree_cache.clear()
    polystrata_hub._checked.clear()


class _Either:
    """An AsyncClient that asks the Hugging Face stand-in for huggingface.co and the given client for the rest."""

    def __init__(self, other, answer):
        self.other, self.hf = other, _REAL(transport=httpx.MockTransport(answer))

    def _of(self, url):
        return self.hf if str(url).startswith(hub.HF) else self.other

    def get(self, url, **kw):
        return self._of(url).get(url, **kw)

    def stream(self, method, url, **kw):
        return self._of(url).stream(method, url, **kw)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        await self.hf.aclose()
        await self.other.aclose()


_REAL = httpx.AsyncClient


def test_a_search_tells_what_runs(hf, run):
    r = run(polystrata.search("fine tune q4_k_m"))
    assert hf["query"]["search"] == "fine tune" and hf["query"]["filter"] == "gguf"  # the quantization is no word of a name
    x, = r["found"]
    assert (x["family"], x["like"], x["sizes"][0]["model"]) == ("tuner/Fine-GGUF", "Qwen4-35B-A3B", "Q4_K_M")
    assert x["sizes"][0]["tps"] > 0
    assert [(o["id"], o["why"]) for o in r["other"]] == [("else/Dense-GGUF", "not a mixture-of-experts model")]
    run(polystrata.search("https://huggingface.co/tuner/Fine-GGUF/tree/main"))
    assert run(polystrata.search("  "))["found"] == []


BODY = {"repo": "tuner/Fine-GGUF", "name": "Q4_K_M/Fine-Q4_K_M", "vision": True}


def test_a_fine_tune_is_downloaded_checked_and_set_up(hf, run, tmp_path):
    t = install("", "", **{k: v for k, v in polystrata.check_install(BODY)["args"].items() if k not in ("family", "model")})
    assert t.status == "done", t.error
    folder, = (tmp_path / "ps" / "data" / "models").glob("tuner-*")
    # the owner is in the names: setup calls a model after its file. Its own draft file and image encoder come along.
    assert sorted(f.name for f in folder.iterdir()) == [
        "flintbox-source.json", "mmproj-BF16.gguf", "mtp-Fine-Q4_K_M.gguf", "tuner-Fine-Q4_K_M-00001-of-00002.gguf",
        "tuner-Fine-Q4_K_M-00002-of-00002.gguf"]
    argv = json.loads((polystrata.program() / "terminal" / "called.json").read_text())["argv"]
    assert argv[argv.index("--custom-gguf") + 1] == str(folder) and argv[argv.index("--vision") + 1] == "yes" and "--family" not in argv
    assert engine.get(t.result["engine"])["extra"] == polystrata.TUNED["qwen4"]
    hf["got"].clear()
    install("", "", repo=BODY["repo"], name=BODY["name"])
    assert not [f for f in hf["got"] if f.startswith(("mtp", "mmproj"))]  # complete files are not fetched again


def test_every_model_has_a_short_folder_of_its_own(tmp_path):
    long = "patch/" + "Qwen4-35B-A3B-Uncensored-" * 8 + "Q4_K_M"
    a, b = (polystrata_hub.folder(tmp_path, f"{o}/x", long).name for o in ("one", "two"))
    assert a != b and a.startswith("one-") and len(a) < 80 and "/" not in a


def test_a_damaged_download_is_not_used(hf):
    hf["damaged"] = "Q4_K_M/Fine-Q4_K_M-00002-of-00002.gguf"
    t = install("", "", repo=BODY["repo"], name=BODY["name"])
    assert t.status == "failed" and "arrived damaged" in t.error
    assert not list((polystrata.home() / "data" / "models").rglob("*00002-of-00002.gguf*"))


def test_nothing_is_downloaded_for_a_model_that_cannot_run(hf):
    t = install("", "", repo="else/Dense-GGUF", name="Dense-Q4_K_M")
    assert t.status == "failed" and "cannot run" in t.error and not polystrata.home().exists()
    t = install("", "", repo="tuner/Fine-GGUF", name="Q8_0/gone")
    assert t.status == "failed" and "has no model" in t.error


@pytest.mark.parametrize("body", [{"repo": "a/../b", "name": "x"}, {"repo": "a/b"}, {"repo": "a/b", "name": "x", "family": "qwen36", "model": "UD-Q2_K_XL"},
                                  {"gguf": "relative.gguf"}])
def test_requests_for_other_models_are_checked(poly, body):  # noqa: F811
    with pytest.raises(ValueError):
        polystrata.check_install(body)


def test_a_file_of_ones_own_is_used_where_it_is(poly, tmp_path):  # noqa: F811
    mine = tmp_path / "mine" / "Mine-Q4_K_M.gguf"
    mine.parent.mkdir()
    mine.write_bytes(gguf())
    t = install("", "", gguf=polystrata.check_install({"gguf": str(mine)})["args"]["gguf"])
    assert t.status == "done", t.error
    m = engine.get(t.result["engine"])
    assert m["gguf"] == str(mine)
    polystrata.delete_model(m["strata"])
    assert mine.exists() and not Path(m["strata"]).exists()  # removed from PolyStrata; the file is the user's


# ------------------------------------------------------------------ Windows' 260 characters
def test_the_release_fits_into_windows_paths(poly, monkeypatch, tmp_path):  # noqa: F811
    """Seen on a computer without long paths: the measurements in PolyStrata's documentation have names of 167 characters."""
    long = "docs/bench-results/" + "m" * 60 + "/requests/" + "0" * 64 + ".json.gz"
    data = source_zip({long: "x", "docs/history/old/plan.md": "x", "docs/FAQ.md": "x", "engine/" + "e" * 107: "x"})
    monkeypatch.setattr(polystrata, "CONTENT", polystrata.content_hash(zipfile.ZipFile(io.BytesIO(data))))
    poly["data"] = data
    seen = []
    real = zipfile.ZipFile.extract
    monkeypatch.setattr(zipfile.ZipFile, "extract", lambda self, m, path=None, pwd=None: seen.append(str(Path(path) / m.filename)) or real(self, m, path, pwd))
    leftover = polystrata.home() / (polystrata.program().name + ".unpack") / "PolyStrata-abc"
    leftover.mkdir(parents=True)
    t = install("", "")
    assert t.status == "done", t.error
    assert (polystrata.program() / "docs" / "FAQ.md").exists() and not (polystrata.program() / "docs" / "bench-results").exists()
    assert not leftover.parent.exists() and not (polystrata.home() / "unpack").exists()
    home = len(str(polystrata.home()))
    user = len(r"C:\Users\a-rather-long-user-name\.flintbox\polystrata")
    assert max(len(p) - home + user for p in seen) < 200
    assert max(len(str(p)) - home + user for p in polystrata.home().rglob("*")) < 200


def test_an_update_keeps_a_fine_tune(hf, poly, run):  # noqa: F811
    eid = install("", "", repo=BODY["repo"], name=BODY["name"]).result["engine"]
    was = engine.get(eid)["gguf"]
    poly.update(NEWER, data=source_zip({"new.txt": "x"}))
    polystrata._release["t"] = 0
    t = install("", "")
    assert t.status == "done", t.error
    m = engine.get(eid)
    assert polystrata.version() == "0.2.21-poly.1" and Path(m["strata"]).parent == polystrata.program() / "terminal"
    assert os.path.dirname(was) in m["gguf"] and Path(was).exists()
    polystrata.delete_model(m["strata"])
    assert not Path(was).exists()
    assert asyncio.run(polystrata.info())["models"] == []


# ------------------------------------------------------------------ the list of every compatible model
def repo(name, downloads, arch="qwen4exp", total=56.4, files=("M-Q4_K_M.gguf", "M-Q2_K.gguf", "mmproj-F16.gguf", "M-BF16.gguf"), **more):
    return {"id": name, "downloads": downloads, "gguf": {"architecture": arch, "total": total * 1e9},
            "siblings": [{"rfilename": f} for f in files], **more}


def test_the_list_keeps_what_is_built_like_polystratas_models():
    got = polystrata_hub.listed([
        repo("a/Small", 5), repo("b/Popular", 900), repo("b/Popular", 900),  # found by two searches
        repo("c/Other-size", 99, total=20.5), repo("d/Other-arch", 99, arch="llama"), repo("e/Closed", 99, gated="manual"),
        repo("f/Only-draft", 99, files=("mtp-M-Q8_0.gguf",)), repo("g/No-info", 99) | {"gguf": None},
        repo("h/Shards", 7, "gemma4", 25.2, ("x/M-UD-Q4_K_M-00001-of-00002.gguf", "x/M-UD-Q4_K_M-00002-of-00002.gguf"))])
    assert [(r["id"], r["family"]) for r in got] == [("b/Popular", "qwen4"), ("h/Shards", "gemma4"), ("a/Small", "qwen4")]
    assert got[0]["files"] == [["M-Q2_K", "Q2_K"], ["M-Q4_K_M", "Q4_K_M"]] and got[1]["files"] == [["x/M-UD-Q4_K_M", "UD-Q4_K_M"]]


def test_a_file_size_is_estimated_from_the_other_sizes():
    known = {"Q2_K": 12.0, "Q4_K_M": 20.0}
    assert polystrata_hub.guess_gb("Q4_K_M", known) == 20
    assert 12 < polystrata_hub.guess_gb("Q3_K_M", known) < 20 < polystrata_hub.guess_gb("Q8_0", known) < 40
    assert polystrata_hub.guess_gb("IQ1_S", known) < 12


@pytest.fixture
def listing(monkeypatch, tmp_path):
    """listing(answer): the pages of Hugging Face's model search; returns the list of searches made."""
    asked = []

    def start(answer):
        async def pages(c, q):
            asked.append(q)
            return answer(q)
        monkeypatch.setattr(polystrata_hub, "_all_pages", pages)
        return asked
    monkeypatch.setattr(polystrata_hub, "INDEX", tmp_path / "cache" / "models.json")
    monkeypatch.setattr(polystrata_hub, "_index_lock", None)
    return start


def test_the_list_is_kept_and_survives_a_missing_network(run, listing, monkeypatch):
    asked = listing(lambda q: [repo("a/M", 1)])
    assert [r["id"] for r in run(polystrata_hub.index())["repos"]] == ["a/M"]
    monkeypatch.setattr(polystrata_hub, "_index_lock", None)
    run(polystrata_hub.index())
    assert len(asked) == len(polystrata_hub.QUERIES)  # not asked again

    def offline(q):
        raise httpx.ConnectError("offline")
    listing(offline)
    for keep, ok in ((0, True), (0, False)):  # old, then none at all
        monkeypatch.setattr(polystrata_hub, "INDEX_KEEP", keep)
        monkeypatch.setattr(polystrata_hub, "_index_lock", None)
        if ok:
            assert run(polystrata_hub.index())["repos"]
            polystrata_hub.INDEX.unlink()
        else:
            with pytest.raises(httpx.ConnectError):
                run(polystrata_hub.index())


def test_an_incomplete_list_is_used_but_not_kept(run, listing):
    def some(q):
        if q == polystrata_hub.QUERIES[0]:
            raise httpx.ReadTimeout("slow")
        return [repo("a/M", 1)]
    listing(some)
    assert run(polystrata_hub.index())["repos"] and not polystrata_hub.INDEX.exists()


def test_every_compatible_model_gets_estimates_and_a_suggested_size(run, listing, monkeypatch):
    listing(lambda q: [repo("a/M", 9), repo("unsloth/Qwen4-35B-A3B-GGUF", 1000), repo("b/Big", 3, files=("M-Q8_0.gguf",))])

    async def no_more(models):
        return {}
    monkeypatch.setattr(polystrata_hub, "more_sizes", no_more)
    monkeypatch.setattr(polystrata, "machine", lambda: PC)
    d = run(polystrata.compatible())
    assert [r[:3] for r in d["repos"]] == [["a/M", 9, "qwen4"], ["b/Big", 3, "qwen4"]]  # PolyStrata's own is in its list already
    assert d["downloads"] == {"unsloth/Qwen4-35B-A3B-GGUF": 1000}
    sizes = d["families"]["qwen4"]["sizes"]
    assert set(sizes) == {"Q2_K", "Q4_K_M", "Q8_0"} and all(r[3] in {q for _, q in r[4]} for r in d["repos"])
    assert sizes["Q2_K"]["tps"] >= sizes["Q4_K_M"]["tps"] >= sizes["Q8_0"]["tps"]


def test_two_programs_do_not_install_at_once(run, tmp_path):
    import subprocess
    import sys
    code = ("import sys,time; from flintbox import polystrata as p; f=open(sys.argv[1],'a+b'); p._lock_file(f,True); "
            "print('has it',flush=True); time.sleep(1.5)")
    p = subprocess.Popen([sys.executable, "-c", code, str(tmp_path / "installing.lock")], stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "has it"
    t = tasks.Task("polystrata", "x")

    async def go():
        async with polystrata._only_here(t, tmp_path / "installing.lock"):
            return p.poll()
    assert run(go()) == 0 and "another Flintbox program" in t.detail  # only after the other one ended
    p.stdout.close()
