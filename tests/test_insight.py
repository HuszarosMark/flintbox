"""insight: what a model file says about itself."""
import pytest

from flintbox import insight


@pytest.mark.parametrize("bad", ['<meta http-equiv="refresh" content="0;url=http://a.invalid">', ["x"], {"a": 1}, float("inf"), True])
def test_a_model_cannot_put_texts_where_numbers_belong(bad):
    """config.json comes from a stranger, and Insight shows its values."""
    cfg = {"architectures": ["LlamaForCausalLM"], "model_type": "llama", **{k: bad for k in (
        "hidden_size", "num_attention_heads", "num_key_value_heads", "num_hidden_layers", "max_position_embeddings", "vocab_size", "num_experts", "num_experts_per_tok", "head_dim", "rope_theta")}}
    a = insight._arch_from_config(cfg)
    assert a["architecture"] == "LlamaForCausalLM" and all(v is None for k, v in a.items() if k not in insight.TEXTS)
    g = insight._arch_from_gguf({"general.architecture": "llama", "llama.block_count": bad, "llama.context_length": bad, "llama.expert_count": bad}, [])
    assert g["layers"] is g["context"] is g["experts"] is None


def test_the_numbers_of_a_model_stay():
    a = insight._arch_from_config({"architectures": ["Q"], "hidden_size": 1024, "num_attention_heads": 16, "num_key_value_heads": 4, "num_hidden_layers": 28,
                                   "rope_theta": 1e6, "quantization_config": {"quant_method": "awq", "bits": 4}, "torch_dtype": "bfloat16"})
    assert (a["hidden"], a["heads"], a["kv_heads"], a["head_dim"], a["layers"], a["rope_theta"], a["quant_bits"], a["quantization"], a["torch_dtype"]) \
        == (1024, 16, 4, 64, 28, 1e6, 4, "awq", "bfloat16")
