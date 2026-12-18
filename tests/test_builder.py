"""builder: the LLM Builder's design maths – parameter counts, layer layout, validation, size advice."""
from flintbox import builder


def test_default_design_is_valid_and_unchanged_by_validation():
    d = builder.default_design()
    assert d["arch"] == "qwen35" and d["start"] == "inherit"
    v = builder.validate(d)
    assert v["dims"] == d["dims"] and v["name"] == d["name"]


def test_parameter_count_adds_up():
    d = builder.default_design()
    p = builder.params(d["arch"], d["dims"])
    # + the final norm (one weight per hidden unit); the output head is tied to the embedding
    assert p["total"] == p["embed"] + p["layers"] + d["dims"]["hidden"]
    assert p["layers"] == sum(p["per_layer"])
    assert len(p["per_layer"]) == d["dims"]["layers"]


def test_qwen35_alternates_linear_and_full_attention():
    assert builder.layer_types("qwen35", 8) == ["linear_attention"] * 3 + ["full_attention"] + \
        ["linear_attention"] * 3 + ["full_attention"]
    assert builder.layer_types("llama", 3) == ["full_attention"] * 3


def test_more_layers_more_parameters():
    d = builder.default_design()
    small = builder.params(d["arch"], d["dims"])["total"]
    big = builder.params(d["arch"], {**d["dims"], "layers": d["dims"]["layers"] * 2})["total"]
    assert big > small


def test_known_laptop_gpu_is_matched():
    assert builder._match_gpu("NVIDIA GeForce RTX 3060 Laptop GPU", 6) > 0


def test_estimate_has_the_fields_the_ui_shows():
    d = builder.default_design()
    hw = {"name": "test GPU", "vram_gb": 24, "ram_gb": 64, "tflops": 80}
    est = builder.estimate(d, hw)
    for key in ("params", "params_txt", "vram_need_gb", "fits", "tokens_rec", "hours"):
        assert key in est
    assert est["params"] == builder.params(d["arch"], d["dims"])["total"]
