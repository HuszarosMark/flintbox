"""Small helpers of the agent, the model inspector and the skills loader."""
from flintbox import agent, insight
from flintbox.tools import hermes


def test_truncate_keeps_both_ends():
    out = agent._truncate("a" * 30 + "b" * 30, 20)
    assert out.startswith("a") and out.endswith("b") and "omitted" in out
    assert agent._truncate("short", 20) == "short"


def test_project_context_reads_agents_md_and_flintbox_md(tmp_path):
    (tmp_path / "AGENTS.md").write_text("Use tabs.", encoding="utf-8")
    (tmp_path / "FLINTBOX.md").write_text("Use British spelling.", encoding="utf-8")
    ctx = agent.project_context(tmp_path)
    assert "Use tabs." in ctx and "Use British spelling." in ctx


def test_project_context_empty_folder(tmp_path):
    assert agent.project_context(tmp_path) == ""


def test_tensor_short_names():
    assert insight.short_name("model.layers.3.self_attn.q_proj.weight") == "self_attn.q_proj.weight"
    assert insight.short_name("lm_head.weight") == "lm_head.weight"


def test_skill_front_matter():
    assert hermes.parse_frontmatter("---\nname: s\n---\nbody") == ({"name": "s"}, "body")


def test_dataprep_signature_ignores_order_and_target():
    from flintbox import dataprep
    a = dataprep.signature({"files": ["b.txt", "a.txt"], "tokens": 1000})
    b = dataprep.signature({"files": ["a.txt", "b.txt"], "tokens": 9999})
    c = dataprep.signature({"files": ["a.txt"]})
    assert a == b and a != c and len(a) == 16


def test_engine_slug():
    from flintbox import engine
    assert engine._slug("Qwen3 4B (Q4_K_M)") == "qwen3-4b-q4_k_m"
    assert engine._slug("!!!") == "model"


def test_rag_slug_is_unique():
    from flintbox import rag
    first = rag.create_collection("Manuals & Specs")["id"]
    second = rag.create_collection("Manuals & Specs")["id"]
    assert first == "manuals-specs" or first.startswith("manuals-specs")
    assert second != first and second.startswith("manuals-specs")
