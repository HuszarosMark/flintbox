"""adapt: Flintbox Model Builder › Adapt a model – methods, validation, the memory estimate and the model search filters."""
import json

import pytest

from flintbox import adapt, apps, dataprep, train


def _folder(tmp_path, fmt="chat"):
    d = tmp_path / f"prep-{fmt}"
    (d / "chat").mkdir(parents=True, exist_ok=True)
    (d / "chat" / "train.jsonl").write_text(json.dumps({"messages": [{"role": "user", "content": "Why is the sky blue?"},
                                                                     {"role": "assistant", "content": "Rayleigh scattering."}]}) + "\n",
                                            encoding="utf-8")
    files = {"text": [], "chat": {"train": "chat/train.jsonl", "eval": "chat/eval.jsonl"}}
    (d / dataprep.MANIFEST).write_text(json.dumps({"format": dataprep.FORMAT, "version": 2, "complete": True, "name": "p",
                                                   "data_format": fmt, "suits": dataprep.SUITS[fmt], "files": files}),
                                       encoding="utf-8")
    return d


def test_qlora_comes_first_and_every_method_has_defaults():
    assert adapt.METHODS[0]["id"] == "qlora" and adapt.METHODS[0].get("top")
    for m in adapt.METHODS:
        d = adapt.defaults(m["id"])
        assert d["method"] == m["id"] and d["learning_rate"] == m["lr"]
        assert adapt.DATA_TYPE[m["id"]] in dataprep.TYPES


def test_validate_fills_in_and_takes_the_test_prompt_from_the_data(tmp_path):
    v = adapt.validate({"method": "qlora", "base_model": "Qwen/Qwen3-1.7B", "data_dir": str(_folder(tmp_path))})
    assert v["load_in_4bit"] is True and v["use_dora"] is False and v["test_prompt"] == "Why is the sky blue?"
    assert adapt.validate({"method": "dora", "base_model": "x/y", "data_dir": str(_folder(tmp_path))})["use_dora"] is True
    assert adapt.validate({"method": "full", "base_model": "x/y", "load_in_4bit": True,
                           "data_dir": str(_folder(tmp_path))})["load_in_4bit"] is False


@pytest.mark.parametrize("cfg,msg", [
    ({"method": "qlora"}, "base model"),
    ({"method": "qlora", "base_model": "x/y"}, "training data"),
    ({"method": "nope", "base_model": "x/y"}, "Unknown method"),
    ({"method": "qlora", "base_model": "x/y", "lora_r": 0, "dataset": "d"}, "lora_r"),
    ({"method": "dpo", "base_model": "x/y", "dataset": "d"}, "preference pairs"),
])
def test_validate_refuses(cfg, msg):
    with pytest.raises(RuntimeError, match=msg):
        adapt.validate(cfg)


def test_a_chat_folder_cannot_train_preferences(tmp_path):
    with pytest.raises(RuntimeError, match="cannot train"):
        adapt.validate({"method": "orpo", "base_model": "x/y", "data_dir": str(_folder(tmp_path))})


def test_a_kept_lora_dataset_still_works(tmp_path):
    train._dirs()
    (train.DATASETS / "kept.jsonl").write_text('{"messages": []}\n', encoding="utf-8")
    assert adapt.validate({"method": "lora", "base_model": "x/y", "dataset": "kept"})["dataset"] == "kept"


def test_vram_estimate_orders_the_methods():
    p = 4.0
    q, lo, full = adapt.vram_gb("qlora", p), adapt.vram_gb("lora", p), adapt.vram_gb("full", p)
    assert q < lo < full
    assert adapt.vram_gb("dpo", p) > q  # two answers per example
    assert adapt.vram_gb("qlora", p, seq=4096) > q
    # measured on an RTX 3060 Laptop, QLoRA, sequence 1024: Qwen3-4B 5.7 GB, Qwen3-0.6B 2.6 GB (peak + CUDA context)
    assert abs(adapt.vram_gb("qlora", 4.02, seq=1024) - 5.7) < 0.4 and abs(adapt.vram_gb("qlora", 0.6, seq=1024) - 2.6) < 0.4
    assert adapt.vram_gb("qlora", p, liger=True) < q  # the Liger kernels keep fewer activations
    assert abs(adapt.vram_gb("dpo", 0.6, seq=1024) - 4.8) < 0.4  # measured: 4.3 GB peak + CUDA context
    assert abs(adapt.vram_gb("continued", 0.6, seq=1024) - 5.4) < 0.4  # measured: 4.9 GB peak (full-length blocks)


def test_params_from_names():
    assert adapt.params_of("Qwen/Qwen3-1.7B") == 1.7
    assert adapt.params_of("HuggingFaceTB/SmolLM2-360M-Instruct") == 0.36
    assert adapt.params_of("whatever", 2.5) == 2.5 and adapt.params_of("no-size") is None


def test_search_filters(run, monkeypatch):
    from datetime import datetime, timedelta, timezone

    from flintbox import hub
    recent = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%d")
    rows = [
        {"id": "Qwen/Qwen3-4B-Instruct-2507", "params_b": 4.0, "created": "2025-08-05T00:00:00Z", "tags": ["qwen3", "conversational"]},
        {"id": "Qwen/Qwen3-4B-Base", "params_b": 4.0, "created": "2025-04-27T00:00:00Z", "tags": ["qwen3"]},
        {"id": "unsloth/Qwen3-4B-Instruct-bnb-4bit", "params_b": 4.0, "created": "2025-08-06T00:00:00Z", "tags": ["conversational"]},
        {"id": "mlc-ai/gemma-3-1b-it-q4f16_1-MLC", "params_b": 1.0, "created": f"{recent}T00:00:00Z", "tags": []},
        {"id": "google/gemma-3-1b-it", "params_b": 1.0, "created": f"{recent}T00:00:00Z", "tags": ["gemma3", "conversational"]},
    ]
    seen = {}

    async def fake(q, sort, task, pmin, pmax, fmt, quant, max_gb, author, limit, license=""):
        seen.update(q=q, license=license, fmt=fmt, author=author)
        return [dict(r) for r in rows]
    monkeypatch.setattr(hub, "search", fake)
    ids = [m["id"] for m in run(adapt.search())]
    assert ids == ["Qwen/Qwen3-4B-Instruct-2507", "google/gemma-3-1b-it"]  # chat only, no quantized copies
    assert [m["id"] for m in run(adapt.search(chat=False))] == ["Qwen/Qwen3-4B-Instruct-2507", "Qwen/Qwen3-4B-Base", "google/gemma-3-1b-it"]
    assert [m["id"] for m in run(adapt.search(family="gemma"))] == ["google/gemma-3-1b-it"]
    got = run(adapt.search(since_months=2))
    assert [m["id"] for m in got] == ["google/gemma-3-1b-it"] and got[0]["released"] == recent
    run(adapt.search(license="apache-2.0"))
    assert seen["license"] == "apache-2.0" and seen["fmt"] == "safetensors"
    # with "official releases only" the family's publisher is searched; a generation in the query is kept
    run(adapt.search("qwen3", official=True))
    assert seen["q"] == "qwen3" and seen["author"] == "Qwen"
    run(adapt.search("qwen instruct", official=True))
    assert seen["q"] == "instruct" and seen["author"] == "Qwen"


def test_the_old_programs_open_the_model_builder():
    assert set(apps.APPS) == {"core", "rag", "serve", "dataprep", "modelbuilder"}
    before = apps.APP
    try:
        for old in ("lora", "builder"):
            apps.set_app(old)
            assert apps.APP == "modelbuilder"
    finally:
        apps.set_app(before)
    assert apps.APPS["modelbuilder"]["port"] == 7880 and "training" in apps.APPS["modelbuilder"]["views"]
