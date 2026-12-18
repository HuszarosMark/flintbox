"""hub: model size and quantisation helpers of the model browser."""
import pytest

from flintbox import hub


def test_parameters_from_repo_name():
    assert hub.parse_params("meta-llama/Llama-3.1-8B-Instruct") == {"params_b": 8.0, "active_b": None}


def test_mixture_of_experts_has_active_parameters():
    assert hub.parse_params("Qwen/Qwen3-30B-A3B") == {"params_b": 30.0, "active_b": 3.0}


@pytest.mark.parametrize("name, quant", [
    ("model-Q4_K_M.gguf", "Q4_K_M"),
    ("x-IQ3_XS.gguf", "IQ3_XS"),
    ("x-q8_0.gguf", "Q8_0"),
    ("x.safetensors", None),
])
def test_quant_of_file_name(name, quant):
    assert hub.quant_of(name) == quant


def test_size_estimate_grows_with_precision():
    q4 = hub.est_size_gb(8, "gguf", "Q4_K_M")
    full = hub.est_size_gb(8, "safetensors")
    assert 3 < q4 < 6
    assert full > 3 * q4 / 1.5
    assert hub.est_size_gb(None, "gguf") is None
