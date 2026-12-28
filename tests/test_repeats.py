"""An agent that goes round in circles is told so, and then stopped."""
import copy
import http.server
import json
import threading

import pytest

from flintbox import agent as agent_mod
from flintbox import config, store
from flintbox.agent import Agent
from flintbox.repeats import SLOW, STOP, STOP_SLOW, WARN, Repeats
from flintbox.tools import Tool


def feed(r, n, name="run_command", args='{"command": "x"}', out="same", **kw):
    return [r.note(name, args, out, **kw) for _ in range(n)]


def test_the_same_call_with_the_same_result_is_noticed_then_ends_the_turn():
    got = feed(Repeats(), STOP)
    assert [bool(note) for note, _ in got] == [i + 1 >= WARN for i in range(STOP)]
    assert [ends for _, ends in got] == [False] * (STOP - 1) + [True]


def test_the_spelling_of_the_arguments_does_not_hide_a_repetition():
    r = Repeats()
    forms = ['{"a": 1, "b": 2}', '{"b":2,"a":1}', {"a": 1, "b": 2}]
    assert [bool(r.note("t", f, "same")[0]) for f in forms] == [False, False, True]


def test_two_calls_in_turns_are_a_circle_too():
    r = Repeats()
    ends = [r.note("t", a, "same")[1] for _ in range(STOP) for a in ('{"q": 1}', '{"q": 2}')]
    assert ends.index(True) == 2 * STOP - 2


def test_a_changing_result_is_progress():
    r = Repeats()
    assert not any(r.note("t", "{}", f"{i} %")[0] for i in range(50))


def test_running_the_tests_again_after_each_edit_is_no_circle():
    r = Repeats()
    for i in range(20):
        r.note("edit_file", json.dumps({"n": i}), "ok", changed=True)
        assert r.note("run_command", '{"command": "pytest"}', "1 failed", changed=True) == ("", False)


def test_waiting_for_something_slow_gets_more_patience():
    got = feed(Repeats(), STOP_SLOW, seconds=SLOW + 1)
    assert [ends for _, ends in got].index(True) == STOP_SLOW - 1


class Stuck:
    """A model that calls the same tool for ever; `every` other answers are something else."""

    def __init__(self):
        self.asked, outer = [], self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.send_error(404)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if not self.path.endswith("/chat/completions"):
                    return self.send_error(404)
                outer.asked.append(body["messages"])
                delta = {"tool_calls": [{"index": 0, "id": f"c{len(outer.asked)}", "function": {"name": "look", "arguments": "{}"}}]}
                out = f"data: {json.dumps({'choices': [{'delta': delta}]})}\n\ndata: [DONE]\n\n".encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


@pytest.fixture
def stuck():
    before = copy.deepcopy(config.load())
    m = Stuck()
    cfg = config.load()
    cfg["providers"] = [{"id": "t", "name": "t", "base_url": f"http://127.0.0.1:{m.http.server_port}/v1", "api_key": "", "models": ["m"]}]
    cfg["active"] = {"provider": "t", "model": "m"}
    cfg["max_iterations"] = 6000
    config.save(cfg)
    yield m
    m.http.shutdown()
    m.http.server_close()
    config.save(before)


def test_a_turn_that_goes_in_circles_ends_long_before_the_step_limit(run, workspace, monkeypatch, stuck):
    async def look(ctx):
        return "nothing found"
    monkeypatch.setitem(agent_mod.REGISTRY, "look", Tool("look", "Look", {"type": "object", "properties": {}}, look))
    sid, events = store.create_session(str(workspace), "t")["id"], []

    async def emit(ev):
        events.append(ev)
    final = run(Agent(sid, emit, workspace=str(workspace)).run_turn("Find it"))
    assert final.startswith("[stopped: look was repeated") and len(stuck.asked) == STOP
    assert "same arguments" in next(e for e in events if e["type"] == "error")["text"]
    results = [m["content"] for m in store.get_messages(sid) if m["role"] == "tool"]
    assert results[0] == "nothing found" and "will not help" in results[WARN - 1] and "ended this turn" in results[-1]
