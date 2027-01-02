"""The engine's memory planner: where a model's parts go, from synthetic model profiles (no GGUF, no GPU)."""
import pytest

from flintbox import memplan as mp

MiB, GiB = mp.MiB, mp.GiB


def profile(n=32, dense_mib=100, expert_mib=0, kv_elems=8 * 2 * 128, vocab=32000, embd=4096, ctx_train=32768, **kw):
    p = {"arch": "test", "name": "t", "n_layer": n, "n_embd": embd, "vocab": vocab, "ctx_train": ctx_train,
         "moe": expert_mib > 0, "n_experts": 8 if expert_mib else 0, "dense": [dense_mib * MiB] * n,
         "experts": [expert_mib * MiB] * n, "embd": 250 * MiB, "ple": 0, "output": 250 * MiB, "other": 1 * MiB,
         "kv_full": kv_elems * n, "kv_swa": 0, "window": 0, "attn_layers": n, "file_bytes": 0, "recurrent": False}
    p.update(kw)
    return p


def card(free, display=False):
    return {"name": "Test GPU", "free_mib": free, "total_mib": free, "display": display}


def test_kv_bytes_scale_with_context_and_type():
    p = profile(n=10, kv_elems=1000)
    assert mp.kv_bytes(p, 1000, "f16") == 10 * 1000 * 1000 * 2
    assert mp.kv_bytes(p, 2000, "f16") == 2 * mp.kv_bytes(p, 1000, "f16")
    assert mp.kv_bytes(p, 1000, "q8_0") < mp.kv_bytes(p, 1000, "f16") * 0.55


def test_sliding_window_layers_hold_only_their_window():
    full = profile(n=4, kv_elems=1000)
    swa = profile(n=4, kv_elems=1000, kv_full=1000, kv_swa=3000, window=1024)
    assert mp.kv_bytes(swa, 32768, "f16") < mp.kv_bytes(full, 32768, "f16") / 3


def test_a_small_model_goes_entirely_on_the_card():
    p = mp.plan(profile(n=24, dense_mib=40), 8192, gpu=card(6000), ram_avail=16 * GiB)
    assert p["mode"] == "gpu" and p["ngl"] == "all" and p["ncmoe"] == 0 and p["kv"] == "f16"
    assert p["gpu"]["total_mib"] <= p["budget_mib"]


def test_kv_is_quantized_only_when_that_makes_it_fit():
    prof = profile(n=32, dense_mib=120, kv_elems=8 * 2 * 128)
    big = mp.plan(prof, 32768, gpu=card(9000), ram_avail=32 * GiB)
    assert big["mode"] == "gpu" and big["kv"] == "f16"
    kv_f16 = mp.kv_bytes(prof, 32768, "f16") // MiB
    need = big["gpu"]["total_mib"] + big["reserve_mib"]
    tight = mp.plan(prof, 32768, gpu=card(need - kv_f16 // 3), ram_avail=32 * GiB)
    assert tight["mode"] == "gpu" and tight["kv"] == "q8_0"


def test_a_fixed_kv_type_is_respected():
    p = mp.plan(profile(n=8, dense_mib=10), 4096, gpu=card(8000), ram_avail=8 * GiB, kv="q4_0")
    assert p["kv"] == "q4_0"


def test_moe_keeps_dense_parts_on_the_card_and_moves_the_first_layers_experts():
    prof = profile(n=40, dense_mib=50, expert_mib=400)
    p = mp.plan(prof, 16384, gpu=card(6000), ram_avail=64 * GiB)
    assert p["mode"] == "moe" and p["ngl"] == "all" and 0 < p["ncmoe"] < 40
    assert p["gpu"]["total_mib"] <= p["budget_mib"]
    # one layer's experts more on the card would not fit
    on_gpu = (40 - p["ncmoe"]) * 400
    assert p["gpu"]["weights_mib"] >= on_gpu
    assert p["gpu"]["total_mib"] + 400 > p["budget_mib"]


def test_left_over_vram_becomes_an_expert_cache_only_when_supported():
    prof = profile(n=10, dense_mib=50, expert_mib=3000, n_experts=128, experts_used=2)
    without = mp.plan(prof, 8192, gpu=card(6000), ram_avail=64 * GiB)
    with_cache = mp.plan(prof, 8192, gpu=card(6000), ram_avail=64 * GiB, moe_cache=True)
    assert without["moe_cache_mib"] == 0
    assert with_cache["moe_cache_mib"] > 0
    assert with_cache["gpu"]["total_mib"] + with_cache["moe_cache_mib"] <= with_cache["budget_mib"]


def test_an_expert_cache_too_small_for_one_token_is_left_out():
    """Smaller than the experts one token uses, the cache only swaps: slower than no cache."""
    prof = profile(n=10, dense_mib=50, expert_mib=3000, n_experts=128, experts_used=32)
    assert mp.plan(prof, 8192, gpu=card(6000), ram_avail=64 * GiB, moe_cache=True)["moe_cache_mib"] == 0


def shared(free, mtp_mib=0, drafting=True, kv="f16", **kw):
    prof = profile(n=40, dense_mib=50, expert_mib=400, n_experts=256, experts_used=8, mtp=mtp_mib * MiB,
                   mtp_experts=mtp_mib * MiB * 9 // 10, **kw)
    return prof, mp.plan(prof, 16384, gpu=card(free), ram_avail=64 * GiB, moe_cache=True, moe_share=True, mtp=drafting, kv=kv)


def test_the_expert_cache_replaces_whole_layers_when_the_cpu_takes_the_misses():
    _prof, p = shared(6000)
    assert p["mode"] == "moe" and p["ncmoe"] == 40 and p["moe_cache_mib"] > 400 and not p["mtp"]
    assert p["gpu"]["total_mib"] + p["moe_cache_mib"] <= p["budget_mib"]
    a = mp.args(p, {"--moe-cache-mib", "--moe-cache-cpu-share"})
    assert a[a.index("--moe-cache-cpu-share") + 1] == "0.8" and "--spec-type" not in a


def test_the_prediction_layer_drafts_only_beside_a_big_enough_cache():
    _prof, roomy = shared(7000, mtp_mib=450)
    assert roomy["mtp"] and roomy["moe_cache_mib"] >= 40 * 400 * 8 / 256
    assert roomy["gpu"]["total_mib"] + roomy["moe_cache_mib"] <= roomy["budget_mib"]
    a = mp.args(roomy, {"--moe-cache-mib"})
    assert a[a.index("--spec-type") + 1] == "draft-mtp" and "drafting" in mp.describe(roomy)
    _prof, off = shared(7000, mtp_mib=450, drafting=False)
    assert not off["mtp"] and off["moe_cache_mib"] > roomy["moe_cache_mib"]
    assert a[a.index("--n-cpu-moe") + 1] == "40"  # room enough: the whole prediction layer is on the card
    _prof, off = shared(7000, mtp_mib=450, drafting=False)
    assert not off["mtp"] and off["moe_cache_mib"] > roomy["moe_cache_mib"]
    at = lambda cache, **kw: shared(roomy["gpu"]["total_mib"] + roomy["reserve_mib"] - 405 + cache, mtp_mib=450, **kw)[1]  # noqa: E731
    assert at(140)["mtp"] and 120 <= at(140)["moe_cache_mib"] <= 140  # a quarter of what one token uses (500 MiB here)
    tight = at(40)
    assert not tight["mtp"] and tight["moe_cache_mib"] > 0


def test_the_prediction_layers_experts_stay_in_ram_when_room_is_short():
    """They are nine tenths of the layer. In RAM they use the same cache as the others, so drafting pays on a much fuller card."""
    _prof, off = shared(7000, mtp_mib=450, drafting=False)
    free = 7000 - off["moe_cache_mib"] + 600  # 600 MiB for the cache without drafting
    _prof, off = shared(free, mtp_mib=450, drafting=False)
    _prof, p = shared(free, mtp_mib=450)
    assert p["mtp"] and p["ncmoe"] == 40
    a = mp.args(p, {"--moe-cache-mib"})
    assert a[a.index("--n-cpu-moe") + 1] == "41"  # the prediction layer comes after the 40 others
    assert off["moe_cache_mib"] - p["moe_cache_mib"] < 300  # not 450 and its buffers
    assert p["ram"]["total_mib"] - off["ram"]["total_mib"] in (404, 405)
    assert p["gpu"]["total_mib"] + p["moe_cache_mib"] <= p["budget_mib"]
    b = mp.args(off, {"--moe-cache-mib"})
    assert b[b.index("--n-cpu-moe") + 1] == "40"


def planned(free, ctx, kv="auto", mtp=True, **kw):
    """Like Qwen4-35B-A3B: one token uses 480 MiB of experts, and 10 of 40 layers have a KV cache (400 MiB at 16k in f16)."""
    prof = profile(n=40, dense_mib=50, expert_mib=384, n_experts=256, experts_used=8, mtp=464 * MiB, mtp_experts=432 * MiB,
                   **{"attn_layers": 10, "kv_full": 12800, "ctx_train": 1 << 20, **kw})
    return mp.plan(prof, ctx, gpu=card(free), ram_avail=64 * GiB, moe_cache=True, moe_share=True, mtp=mtp, kv=kv)


def edge(ctx, cache, **kw):
    """The plan where an f16 KV cache leaves `cache` MiB for the experts without drafting."""
    p = planned(9000, ctx, kv="f16", mtp=False)
    return planned(p["gpu"]["total_mib"] + p["reserve_mib"] + cache, ctx, **kw)


def test_a_smaller_kv_cache_makes_room_for_drafting():
    p = edge(32768, 220)
    assert p["mtp"] and p["kv"] == "q8_0" and p["moe_cache_mib"] >= 0.25 * 480 and any("room for drafting" in n for n in p["notes"])
    assert p["gpu"]["total_mib"] + p["moe_cache_mib"] <= p["budget_mib"]
    off = edge(32768, 220, kv="f16")  # the user's own choice stays
    assert not off["mtp"] and off["kv"] == "f16"


def test_a_smaller_kv_cache_only_for_a_much_bigger_expert_cache():
    assert edge(65536, 200, mtp=False)["kv"] == "q8_0"  # 750 MiB more
    assert edge(32768, 200, mtp=False)["kv"] == "q8_0"  # 375 MiB more
    assert edge(16384, 400, mtp=False)["kv"] == "f16"  # only 190 MiB more: slower
    assert edge(32768, 1500, mtp=False)["kv"] == "f16"  # big enough already


def test_a_smaller_kv_cache_has_to_bring_more_where_every_layer_has_one():
    """q8_0 costs work in every layer with a KV cache: with one in all layers the same room made Inkling-2-Mini slower."""
    every = {"attn_layers": 40, "kv_full": 12800, "mtp": False}
    assert edge(32768, 400, **every)["kv"] == "f16"  # 375 MiB more, enough for a model with few such layers
    assert edge(65536, 200, **every)["kv"] == "q8_0"  # 750 MiB more


def test_a_card_that_holds_most_experts_keeps_whole_layers():
    _prof, p = shared(14000, mtp_mib=450)
    assert p["mode"] == "moe" and 0 < p["ncmoe"] < 40 and not p["mtp"]


def test_a_dense_model_too_big_for_the_card_offloads_the_last_layers():
    p = mp.plan(profile(n=32, dense_mib=400), 8192, gpu=card(6000), ram_avail=64 * GiB)
    assert p["mode"] == "partial" and 0 < p["ngl"] < 32
    assert p["gpu"]["total_mib"] <= p["budget_mib"]
    assert p["ram"]["weights_mib"] > 0


def test_nothing_fits_runs_on_the_cpu():
    p = mp.plan(profile(n=32, dense_mib=400), 8192, gpu=card(300), ram_avail=64 * GiB)
    assert p["mode"] == "cpu" and p["ngl"] == 0
    assert "--device" in mp.args(p, {"--device"}) and "none" in mp.args(p, {"--device"})


def test_without_a_card_the_context_shrinks_to_what_ram_holds():
    prof = profile(n=32, dense_mib=50, kv_elems=8 * 2 * 128, ctx_train=262144)
    p = mp.plan(prof, 262144, gpu=None, ram_avail=12 * GiB, ram_keep_gib=4)
    assert p["mode"] == "cpu" and p["ctx"] < 262144
    assert mp.kv_bytes(prof, p["ctx"], p["kv"]) <= 12 * GiB


def test_context_is_capped_at_what_the_model_was_trained_for():
    p = mp.plan(profile(ctx_train=4096), 32768, gpu=card(20000), ram_avail=32 * GiB)
    assert p["ctx"] == 4096 and p["notes"]


def test_a_display_card_keeps_a_bigger_reserve():
    a = mp.plan(profile(), 4096, gpu=card(6000, display=True), ram_avail=16 * GiB)
    b = mp.plan(profile(), 4096, gpu=card(6000, display=False), ram_avail=16 * GiB)
    assert a["reserve_mib"] > b["reserve_mib"] and a["budget_mib"] < b["budget_mib"]


def test_vram_the_model_already_holds_counts_when_restarting():
    prof = profile(n=40, dense_mib=50, expert_mib=400)
    cold = mp.plan(prof, 8192, gpu=card(2000), ram_avail=64 * GiB)
    warm = mp.plan(prof, 8192, gpu=card(2000), ram_avail=64 * GiB, own_mib=3000)
    assert warm["budget_mib"] == cold["budget_mib"] + 3000


def test_the_prompt_cache_takes_spare_ram_only():
    prof = profile(n=8, dense_mib=10)
    rich = mp.plan(prof, 4096, gpu=card(8000), ram_avail=64 * GiB, cache_ram=True)
    poor = mp.plan(prof, 4096, gpu=card(8000), ram_avail=int(4.5 * GiB), cache_ram=True)
    assert rich["cache_ram_mib"] == 8192
    assert poor["cache_ram_mib"] == 0
    assert "--cache-ram" in mp.args(rich, {"--cache-ram"})
    assert "--cache-ram" not in mp.args(rich, set())


def test_too_little_ram_is_reported():
    p = mp.plan(profile(n=40, dense_mib=50, expert_mib=900), 8192, gpu=card(4000), ram_avail=8 * GiB)
    assert any("RAM" in n for n in p["notes"])


def test_args_only_use_switches_the_server_knows():
    prof = profile(n=10, dense_mib=50, expert_mib=3000, n_experts=128, experts_used=2)
    p = mp.plan(prof, 8192, gpu=card(6000), ram_avail=64 * GiB, moe_cache=True)
    a = mp.args(p, {"--moe-cache-mib", "--fit"})
    assert a[a.index("--n-cpu-moe") + 1] == str(p["ncmoe"])
    assert "--moe-cache-mib" in a and a[a.index("--fit") + 1] == "off"
    assert "--moe-cache-mib" not in mp.args(p, set())


@pytest.mark.parametrize("name,parts", [("m.gguf", 1), ("m-00001-of-00003.gguf", 3)])
def test_shards(tmp_path, name, parts):
    assert len(mp.shards(tmp_path / name)) == parts


def test_describe_is_one_readable_line():
    p = mp.plan(profile(), 4096, gpu=card(8000), ram_avail=16 * GiB, cache_ram=True)
    s = mp.describe(p)
    assert "plan:" in s and "\n" not in s


def test_ram_and_gpu_queries_do_not_fail():
    r = mp.ram()
    assert r["total"] >= r["available"] >= 0
    assert isinstance(mp.gpus(0), list)


def write_gguf(path, meta, tensors):
    """A tiny GGUF header written by hand (F16 tensors, no data)."""
    import struct

    def s(x):
        b = x.encode()
        return struct.pack("<Q", len(b)) + b
    kv = [s("general.architecture") + struct.pack("<I", 8) + s("test")]
    kv += [s(f"test.{k}") + struct.pack("<I", 4) + struct.pack("<I", v) for k, v in meta.items()]
    body = b"GGUF" + struct.pack("<I", 3) + struct.pack("<Q", len(tensors)) + struct.pack("<Q", len(kv)) + b"".join(kv)
    for name, dims in tensors:
        body += s(name) + struct.pack("<I", len(dims)) + b"".join(struct.pack("<Q", d) for d in dims)
        body += struct.pack("<I", 1) + struct.pack("<Q", 0)  # F16, offset
    path.write_bytes(body + b"\0" * 64)
    return path


META = {"block_count": 2, "embedding_length": 64, "attention.head_count": 4, "attention.head_count_kv": 2,
        "context_length": 2048}


def test_profile_of_a_real_gguf_header(tmp_path):
    """Two layers, one with attention, MoE experts and a tied head."""
    p = mp.profile(write_gguf(tmp_path / "tiny.gguf", META, [
        ("token_embd.weight", [64, 100]), ("blk.0.attn_k.weight", [64, 32]), ("blk.0.attn_v.weight", [64, 32]),
        ("blk.0.ffn_up_exps.weight", [64, 128, 4]), ("blk.1.ffn_up_exps.weight", [64, 128, 4]),
        ("blk.1.ssm_in.weight", [64, 64])]))
    assert p["n_layer"] == 2 and p["moe"] and p["attn_layers"] == 1 and p["recurrent"]
    assert p["experts"][0] == 64 * 128 * 4 * 2 and p["dense"][0] == 2 * 64 * 32 * 2
    assert p["output"] == p["embd"] == 64 * 100 * 2  # tied head
    assert p["kv_full"] == 2 * (16 + 16)  # 2 kv heads x (k 16 + v 16), only layer 0
    assert p["mtp"] == 0


def test_linear_attention_layers_keep_no_kv_cache(tmp_path):
    """Qwen3.5: three linear-attention layers (a combined q/k/v tensor and ssm_*), then a full-attention one."""
    lin = lambda i: [(f"blk.{i}.attn_qkv.weight", [64, 96]), (f"blk.{i}.ssm_out.weight", [64, 64])]  # noqa: E731
    p = mp.profile(write_gguf(tmp_path / "hybrid.gguf", {**META, "block_count": 4}, [
        ("token_embd.weight", [64, 100]), *lin(0), *lin(1), *lin(2), ("blk.3.attn_k.weight", [64, 32])]))
    assert p["attn_layers"] == 1 and p["recurrent"] and p["kv_layer"] == [0, 0, 0, 64] and p["kv_full"] == 64
    old = mp.profile(write_gguf(tmp_path / "gpt.gguf", META, [
        ("token_embd.weight", [64, 100]), ("blk.0.attn_qkv.weight", [64, 96])]))
    assert old["attn_layers"] == 1  # a combined tensor alone is usual attention


def test_looped_layers_have_a_kv_cache_for_every_pass(tmp_path):
    """Neutrino-2 runs its middle layers three times. Counted once, the plan filled the card too full, Windows moved the rest to
    RAM, and the model read 16 instead of 134 tokens/s."""
    layers = [("token_embd.weight", [64, 100]), *((f"blk.{i}.attn_k.weight", [64, 32]) for i in range(4))]
    plain = mp.profile(write_gguf(tmp_path / "plain.gguf", {**META, "block_count": 4}, layers))
    loop = mp.profile(write_gguf(tmp_path / "loop.gguf", {**META, "block_count": 4, "loop.start": 1, "loop.end": 3, "loop.count": 3}, layers))
    assert loop["kv_layer"] == [k * n for k, n in zip(plain["kv_layer"], (1, 3, 3, 1))]
    assert loop["kv_full"] == 2 * plain["kv_full"] and loop["dense"] == plain["dense"]


def test_prediction_layers_are_not_planned_for(tmp_path):
    """llama-server does not load the multi-token-prediction layers at the end: they take no memory."""
    p = mp.profile(write_gguf(tmp_path / "mtp.gguf", {**META, "nextn_predict_layers": 1}, [
        ("token_embd.weight", [64, 100]), ("blk.0.attn_k.weight", [64, 32]), ("blk.0.ffn_up_exps.weight", [64, 128, 4]),
        ("blk.1.attn_k.weight", [64, 32]), ("blk.1.ffn_up_exps.weight", [64, 128, 4]),
        ("blk.1.nextn.eh_proj.weight", [128, 64])]))
    assert p["n_layer"] == 1 and p["attn_layers"] == 1 and len(p["experts"]) == 1 and not p["recurrent"]
    assert p["mtp"] == (64 * 32 + 64 * 128 * 4 + 128 * 64) * 2 and p["mtp_experts"] == 64 * 128 * 4 * 2


def test_the_sparse_attention_indexer_has_its_own_key_cache(tmp_path):
    p = mp.profile(write_gguf(tmp_path / "idx.gguf", {**META, "block_count": 1}, [
        ("token_embd.weight", [64, 100]), ("blk.0.attn_k.weight", [64, 32]), ("blk.0.indexer.k_proj.weight", [64, 24])]))
    assert p["kv_full"] == 2 * (16 + 16) + 2 * 24


def test_the_output_layer_is_part_of_a_partial_offload():
    """llama-server counts the output layer as one of -ngl and puts it on the card first."""
    p = mp.plan(profile(dense_mib=100, kv_elems=0), 4096, gpu=card(3000), ram_avail=32 * GiB, moe_share=True)
    assert p["mode"] == "partial" and p["ngl"] == p["layers"] + 1
    prof = profile(dense_mib=100, kv_elems=0)
    prof["output"] = 1000 * mp.MiB
    big = mp.plan(prof, 4096, gpu=card(3000), ram_avail=32 * GiB, moe_share=True)
    assert big["layers"] < p["layers"] and big["gpu"]["total_mib"] <= big["budget_mib"]
    assert any("unusually big" in n for n in big["notes"]) and not any("unusually big" in n for n in p["notes"])


def test_only_the_layers_with_a_kv_cache_pay_for_it():
    n, per = 32, 2 * 4 * 256
    prof = {**profile(n=n, dense_mib=120), "kv_layer": [per if i % 4 == 3 else 0 for i in range(n)], "swa_layers": [],
            "kv_full": per * n // 4}
    by = mp.kv_by_layer(prof, 16384, "f16")
    assert by[0] == 0 and by[3] == per * 16384 * 2 and sum(by) == mp.kv_bytes(prof, 16384, "f16")


def test_a_quantized_kv_cache_is_used_when_it_brings_more_layers_onto_the_card():
    prof = profile(n=32, dense_mib=100, kv_elems=2048)
    p = mp.plan(prof, 65536, gpu=card(4500), ram_avail=64 * GiB, moe_share=True)
    f16 = mp.plan(prof, 65536, gpu=card(4500), ram_avail=64 * GiB, moe_share=True, kv="f16")
    assert p["mode"] == "partial" and p["kv"] == "q8_0" and p["layers"] > f16["layers"]


def test_a_hybrid_model_with_a_value_per_layer_gets_a_plan(tmp_path):
    """Nemotron 3 lists its key/value heads per layer (52 numbers, 0 for the Mamba and expert layers). The header reader
    dropped such lists, the planner failed, and llama.cpp's own fitting left the card half empty."""
    import struct

    from flintbox.insight import PER_LAYER

    def text(x):
        return struct.pack("<Q", len(x)) + x.encode()

    def item(k, kind, v):
        return text(k) + struct.pack("<I", kind) + v

    def numbers(v):
        return struct.pack("<IQ", 5, len(v)) + struct.pack(f"<{len(v)}i", *v)
    a, n = "nemotron_h_moe", 52
    heads = [2 if i % 9 == 5 else 0 for i in range(n)]
    meta = [item("general.architecture", 8, text(a)), item(f"{a}.block_count", 4, struct.pack("<I", n)),
            item(f"{a}.embedding_length", 4, struct.pack("<I", 2688)), item(f"{a}.context_length", 4, struct.pack("<I", 1 << 20)),
            item(f"{a}.attention.head_count", 4, struct.pack("<I", 32)), item(f"{a}.attention.head_count_kv", 9, numbers(heads)),
            item(f"{a}.attention.key_length", 4, struct.pack("<I", 128)), item(f"{a}.attention.value_length", 4, struct.pack("<I", 128)),
            item(f"{a}.expert_count", 4, struct.pack("<I", 128)), item(f"{a}.expert_used_count", 4, struct.pack("<I", 6)),
            item("tokenizer.ggml.token_type", 9, numbers([1] * (PER_LAYER + 1)))]
    tensors = [("token_embd.weight", (2688, 131072), 12)]
    for i in range(n):
        if heads[i]:
            tensors.append((f"blk.{i}.attn_k.weight", (2688, 256), 8))
        elif i % 2:
            tensors.append((f"blk.{i}.ffn_up_exps.weight", (2688, 1856, 128), 12))
            tensors.append((f"blk.{i}.ffn_down_exps.weight", (1856, 2688, 128), 12))
        else:
            tensors.append((f"blk.{i}.ssm_in.weight", (2688, 10304), 12))
    raw = b"GGUF" + struct.pack("<IQQ", 3, len(tensors), len(meta)) + b"".join(meta)
    for name, dims, kind in tensors:
        raw += text(name) + struct.pack("<I", len(dims)) + struct.pack(f"<{len(dims)}Q", *dims) + struct.pack("<IQ", kind, 0)
    f = tmp_path / "nemotron.gguf"
    f.write_bytes(raw)
    prof = mp.profile(f)
    assert prof["attn_layers"] == sum(map(bool, heads)) and prof["kv_full"] == sum(heads) * 256 and prof["recurrent"]
    p = mp.plan(prof, 16384, gpu={"name": "12 GB", "free_mib": 11500, "display": True}, ram_avail=48 << 30)
    assert p["mode"] == "moe" and 0 < p["ncmoe"] < n
    assert p["budget_mib"] - p["gpu"]["total_mib"] < 1100  # less than one more layer of experts would still fit


@pytest.mark.parametrize("kind, bits", [(42, 2.25), (99, 3.0)])  # Q2_0, and a format that does not exist yet
def test_a_new_weight_format_is_not_taken_for_sixteen_bits(tmp_path, kind, bits):
    """A 9.7 GB file of Nemotron in Q2_0 counted as 60 GB, so most of a model that fits on the card went to the CPU."""
    import struct

    def text(x):
        return struct.pack("<Q", len(x)) + x.encode()
    size = int(1024 * 1024 * bits / 8)
    names = ["blk.0.ffn_up.weight", "blk.1.ffn_up.weight", "blk.2.ffn_up.weight"]
    meta = text("general.architecture") + struct.pack("<I", 8) + text("t") + text("t.block_count") + struct.pack("<II", 4, 3)
    raw = b"GGUF" + struct.pack("<IQQ", 3, 3, 2) + meta
    for i, n in enumerate(names):
        raw += text(n) + struct.pack("<I2Q", 2, 1024, 1024) + struct.pack("<IQ", kind, i * size)
    raw += b"\0" * (-len(raw) % 32) + b"\0" * (3 * size)
    f = tmp_path / "new.gguf"
    f.write_bytes(raw)
    assert mp.profile(f)["dense"] == [size] * 3
