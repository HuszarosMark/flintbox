"""Approval cards, connectors and the server of VS Code: regressions."""
# ruff: noqa: F811
import pytest
from flintbox import store
from flintbox.agent import Agent
from flintbox.tools import REGISTRY, ToolContext, load_builtin
load_builtin()


@pytest.mark.parametrize("command", ["Remove-Item -Recurse -Force C:/somewhere-else", "git push --force"])
def test_a_risky_command_says_so_in_ask_mode_and_offers_no_always(run, workspace, command):
    """The card hides "Always" when the question has a reason: a risky command needs one in Ask mode too."""
    s = store.create_session(str(workspace), "t")
    store.update_session(s["id"], meta={"permission_mode": "ask"})
    asked = []

    async def emit(ev):
        if ev["type"] == "approval":
            asked.append(ev)
            a.resolve(ev["id"], "deny")
    a = Agent(s["id"], emit, workspace=str(workspace))
    run(a.permit(REGISTRY["run_command"], {"command": command}, ToolContext(s["id"], workspace, 1, emit, a)))
    assert asked[0]["reason"] or asked[0]["guard"], "the card gets no reason, so it shows 'Always, in this conversation'"
