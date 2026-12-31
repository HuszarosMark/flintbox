"""The agent, its tools and its answers: regressions."""
# ruff: noqa: F811
import asyncio
import json
import os
import shutil
import sys
import time
from pathlib import Path
import httpx
import pytest
from fastapi.testclient import TestClient
from flintbox import assistant, auth, cmdcheck, config, engine, guard, llm, rag, server, store
from flintbox.agent import Agent, _est
from flintbox.tools import REGISTRY, ToolContext, load_builtin, fs, shell, web
load_builtin()
RG = Path(__file__).resolve().parents[1] / "build/dist/Flintbox/tools/rg/rg.exe"
windows = pytest.mark.skipif(sys.platform != "win32", reason="PowerShell")


@pytest.fixture
def cfg(monkeypatch):
    c = json.loads(json.dumps(config.load()))
    monkeypatch.setattr(config, "load", lambda *a, **k: c)
    c["providers"] = [{"id": "t", "name": "T", "base_url": "http://127.0.0.1:1/v1", "api_key": "", "models": ["m"], "context_length": 32768}]
    c["active"] = {"provider": "t", "model": "m"}
    c["mcpServers"] = {}
    return c


@pytest.fixture
def make(cfg, workspace):
    """make(**meta) -> (agent, ctx, events)"""
    def go(private=False, **meta):
        s = store.create_session(str(workspace), "New conversation", meta={"permission_mode": "yolo", **meta}, private=private)
        events = []

        async def emit(ev):
            events.append(ev)
        a = Agent(s["id"], emit, workspace=str(workspace))
        return a, ToolContext(s["id"], workspace, 1, emit, a, extra={"changed": set()}), events
    return go


@pytest.fixture
def client():
    with TestClient(server.app, base_url="http://127.0.0.1", headers=auth.headers(), raise_server_exceptions=False) as c:
        yield c


def sse(*deltas, finish="stop"):
    evs = [{"choices": [{"delta": d}]} for d in deltas] + [{"choices": [{"delta": {}, "finish_reason": finish}]}]
    return "".join(f"data: {json.dumps(e, ensure_ascii=False)}\n\n" for e in evs) + "data: [DONE]\n\n"


def model(monkeypatch, answer):
    """A model server; answer(request body, number) -> the text of the stream, or an httpx.Response. Returns the bodies it got."""
    asked = []

    def handle(request):
        asked.append(json.loads(request.content))
        r = answer(asked[-1], len(asked))
        return r if isinstance(r, httpx.Response) else httpx.Response(200, content=r.encode("utf-8"))
    real = httpx.AsyncClient
    monkeypatch.setattr(llm.httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(handle)))
    return asked


def tool(name, args, cid="c1"):
    return {"tool_calls": [{"index": 0, "id": cid, "function": {"name": name, "arguments": args if isinstance(args, str) else json.dumps(args)}}]}


def call(name, /, **args):
    return {"id": "x", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


def test_a_failed_write_to_a_folder_does_not_block_rewind(make, workspace, run):
    """Rewind restores the changed files, also when one call tried to write to a path that is a folder."""
    a, ctx, _ = make()
    (workspace / "src").mkdir()
    (workspace / "b.txt").write_text("before", encoding="utf-8")
    run(a.exec_tool(call("write_file", path="src", content="x"), ctx))
    run(a.exec_tool(call("write_file", path="b.txt", content="after"), ctx))
    try:
        store.rewind(ctx.session_id, 1)
    except OSError as e:
        pytest.fail(f"rewind failed: {e!r}; b.txt still holds {(workspace / 'b.txt').read_text()!r}")
    assert (workspace / "b.txt").read_text() == "before"


@pytest.mark.parametrize("url", ["https://learn.example.com/windows/disk-management-overview-guide", "https://blog.example/task-management-dashboard-tutorial"])
def test_an_ordinary_web_address_is_no_key(make, url):
    """A page whose address contains words like disk-… or task-… can be opened."""
    a, ctx, _ = make()
    assert a._decide(REGISTRY["web_fetch"], {"url": url}, ctx)[:2] == ("allow", "")


def test_commands_keep_their_path(cfg, monkeypatch):
    """PATH holds no key only because one of its folders is called task-…; without it no program is found."""
    monkeypatch.setenv("PATH", os.environ["PATH"] + os.pathsep + r"C:\dev\task-management-dashboard-app\node_modules\.bin")
    assert "PATH" in {k.upper() for k in guard.command_env(cfg)}


def test_an_answer_that_mentions_the_closing_think_tag_stays_whole(cfg, monkeypatch, run):
    """The server sent the reasoning separately, so </think> in the answer is part of the answer."""
    model(monkeypatch, lambda b, n: sse({"reasoning_content": "Easy."}, {"content": "Use this: "}, {"content": '`text.split("</think>")[-1]`'}))
    r = run(llm.LLM(cfg["providers"][0], "m").complete([], []))
    assert r["content"] == 'Use this: `text.split("</think>")[-1]`'


def test_the_user_is_told_when_their_message_was_shortened(make, monkeypatch, run):
    """When a message is too long for the context, the user learns that the model did not get all of it."""
    a, _, events = make()
    asked = model(monkeypatch, lambda b, n: sse({"content": "Here is the summary."}))
    text = "Summarize this. " + "lorem ipsum " * 20000 + "THE-MIDDLE " + "dolor sit " * 20000
    run(a.run_turn(text))
    whole = any("THE-MIDDLE" in str(m["content"]) for m in asked[-1]["messages"])
    told = [e for e in events if e["type"] in ("error", "status", "compacted", "hint", "notice", "warning")]
    assert whole or told, f"events: {[e['type'] for e in events]}"


def test_page_assistants_do_not_send_back_broken_json(cfg, monkeypatch, run):
    """A tool call that was cut off is not repeated to the server as broken JSON (llama.cpp refuses such a request)."""
    asked = model(monkeypatch, lambda b, n: sse(tool("web_fetch", '{"url": "http'), finish="length") if n == 1 else sse({"content": "done"}))

    async def go():
        r = assistant.start("adapt", [{"role": "user", "content": "hi"}], {})
        await r["task"]
    run(go())
    sent = [tc["function"]["arguments"] for m in asked[1]["messages"] for tc in m.get("tool_calls") or []]
    assert all(llm._is_object(x) for x in sent), sent


@pytest.mark.parametrize("text, finish", [
    ('<tool_call>\n{"name": "write_file", "arguments": {"path": "a.txt", "content": "half of', "length"),
    ('<tool_call>\n{"name": "write_file", "arguments": {"path": "a.py", "content": "line 1\nline 2"}}\n</tool_call>', "stop")],
    ids=["cut off", "raw line break"])
def test_a_tool_call_in_text_that_cannot_be_read_is_not_the_answer(make, monkeypatch, run, text, finish):
    """The call runs, or the model hears that it did not; the turn does not end with the raw markup as its answer."""
    a, _, _ = make()
    model(monkeypatch, lambda b, n: sse({"content": text}, finish=finish) if n == 1 else sse({"content": "All done."}))
    assert run(a.run_turn("write the file")) == "All done."


def test_the_answer_fits_into_what_the_prompt_leaves(make, cfg, monkeypatch, run):
    """A server that refuses prompt + max_tokens above its context (vLLM) can be used with a context of 8,192."""
    cfg["providers"][0]["context_length"] = 8192
    a, _, _ = make()

    def answer(b, n):
        used = _est(b["messages"]) + _est(b.get("tools") or [])
        if used + b["max_tokens"] > 8192:
            return httpx.Response(400, json={"message": f"maximum context length is 8192 tokens, you requested {used} + {b['max_tokens']}"})
        return sse({"content": "Hello."})
    model(monkeypatch, answer)
    assert run(a.run_turn("hi")) == "Hello."


def test_stop_works_while_the_knowledge_base_is_searched(make, monkeypatch, run):
    """Stop ends the turn soon, also during the search before the answer."""
    a, _, _ = make(collections=["c"])

    async def search(*x, **k):
        await asyncio.sleep(4)
        return []
    monkeypatch.setattr(rag, "search", search)
    model(monkeypatch, lambda b, n: sse({"content": "ok"}))

    async def go():
        t = asyncio.create_task(a.run_turn("question"))
        await asyncio.sleep(0.2)
        a.stop_event.set()
        t0 = time.monotonic()
        await t
        return time.monotonic() - t0
    assert run(go()) < 2.5


@pytest.mark.skipif(os.name != "nt", reason="Windows locks open files")
def test_one_open_file_does_not_stop_the_rewind(client, make, workspace, run):
    """The other files come back, and the user hears which one did not."""
    a, ctx, _ = make()
    (workspace / "b.txt").write_text("before", encoding="utf-8")
    run(a.exec_tool(call("write_file", path="new.log", content="x"), ctx))
    run(a.exec_tool(call("write_file", path="b.txt", content="after"), ctx))
    with open(workspace / "new.log"):
        r = client.post(f"/api/sessions/{ctx.session_id}/rewind", json={"turn": 1, "conversation": True})
    assert (r.status_code, (workspace / "b.txt").read_text()) == (200, "before")


@pytest.mark.parametrize("command", [
    "Add-Content $PROFILE 'x'", "cd ~; Remove-Item a.txt", "npm i express", r".venv\Scripts\pip.exe install x", "git -C . push",
    "git -c a=b reset --hard", "Remove-Item x -Rec -Force", "Set-Content .mcp.json x"])
def test_common_spellings_of_risky_commands_ask(workspace, command):
    """What the documentation names as risky, or a file that runs by itself, asks in every usual spelling."""
    assert cmdcheck.check(command, workspace)[0] is False


@pytest.mark.parametrize("command", ["Get-ChildItem | Format-Table", "Get-Date -Format yyyy", "python main.py --format json", "git log --format=%H"])
def test_formatting_output_is_no_change_to_disks(workspace, command):
    """These commands only print something."""
    assert cmdcheck.check(command, workspace) == (True, "")


@pytest.mark.parametrize("args", [{"command": "Get-Content credentials", "cwd": "~/.aws"}, {"command": "Get-Content id_rsa"}])
def test_a_command_that_reads_a_credential_file_asks(make, args):
    """Credential files ask in every mode, also when the folder is given as cwd or the name has no dot."""
    a, ctx, _ = make()
    assert a._decide(REGISTRY["run_command"], args, ctx)[0] == "ask"


@pytest.mark.parametrize("rg", [None, str(RG)], ids=["own search", "ripgrep"])
def test_grep_accepts_a_filter_with_a_folder(make, workspace, monkeypatch, run, rg):
    """glob='src/**/*.py' finds the text in src, as the glob tool does with the same pattern."""
    if rg and not RG.exists():
        pytest.skip("no ripgrep")
    monkeypatch.setattr(fs.shutil, "which", lambda n: rg)
    _, ctx, _ = make()
    (workspace / "src" / "a").mkdir(parents=True)
    (workspace / "src" / "a" / "m.py").write_text("needle\n", encoding="utf-8")
    assert "needle" in run(fs.grep(ctx, "needle", glob="src/**/*.py"))


@pytest.mark.parametrize("rg", [None, str(RG)], ids=["own search", "ripgrep"])
def test_grep_finds_accented_words_in_older_windows_files(make, workspace, monkeypatch, run, rg):
    """read_file and edit_file read cp1250 files; grep must not claim that the text is not there."""
    if rg and not RG.exists():
        pytest.skip("no ripgrep")
    monkeypatch.setattr(fs.shutil, "which", lambda n: rg)
    _, ctx, _ = make()
    (workspace / "old.txt").write_bytes("a szó értéke\n".encode("cp1250"))
    assert "old.txt" in run(fs.grep(ctx, "érték"))


def test_a_single_task_object_starts_one_subagent(make, run):
    """{"goal", "role"} instead of a list is one task (or an error), not one subagent for each field name."""
    a, ctx, _ = make()
    started = []

    async def subagents(tasks, _ctx):
        started.extend(t["goal"] for t in tasks)
        return ["report"] * len(tasks)
    a.run_subagents = subagents
    run(a.exec_tool(call("delegate_task", tasks={"goal": "Find the bug", "role": "explorer"}), ctx))
    assert started in ([], ["Find the bug"])


def test_a_plan_of_plain_texts_is_not_kept_broken(make, run):
    """Steps sent as plain text become steps, or are refused before they are saved and shown."""
    a, ctx, _ = make()
    run(a.exec_tool(call("todo_write", todos=["read", "write"]), ctx))
    assert all(isinstance(t, dict) and t.get("content") for t in a.meta()["todos"]), a.meta()["todos"]


def test_a_patch_without_old_text_does_not_damage_a_skill(make, run):
    """A skill keeps its name and description when the model forgets old_text."""
    from flintbox.tools.hermes import all_skills
    a, ctx, _ = make()
    run(a.exec_tool(call("skill_manage", action="create", name="audit-demo", description="Use for demos", content="Step 1"), ctx))
    run(a.exec_tool(call("skill_manage", action="patch", name="audit-demo", new_text="Step 2"), ctx))
    assert all_skills()["audit-demo"]["description"] == "Use for demos"


def test_a_tolerant_edit_does_not_match_half_a_number(make, workspace, run):
    """'x = 1 ' (with a space) is not in 'x = 10': the edit is refused instead of making 'x = 50'."""
    a, ctx, _ = make()
    (workspace / "p.py").write_text("x = 10\n", encoding="utf-8")
    run(a.exec_tool(call("edit_file", path="p.py", old_text="x = 1 ", new_text="x = 5"), ctx))
    assert (workspace / "p.py").read_text() == "x = 10\n"


@pytest.mark.parametrize("sign", ["\u2028", "\x85"], ids=["U+2028", "U+0085"])
def test_line_separators_in_the_stream_lose_nothing(cfg, monkeypatch, run, sign):
    """These characters are allowed unescaped in JSON; the piece of the answer that holds one must arrive."""
    model(monkeypatch, lambda b, n: sse({"content": "one "}, {"content": f"two{sign}three "}, {"content": "four"}))
    r = run(llm.LLM(cfg["providers"][0], "m").complete([], []))
    assert "two" in r["content"] and "three" in r["content"], r["content"]


def test_one_persona_file_in_another_encoding_does_not_hide_all(client):
    """A persona file put into the folder by hand and saved as ANSI must not take the whole list away."""
    f = config.PERSONAS_DIR / "audit-ansi.md"
    f.write_bytes("---\nname: Saját\n---\nLégy kedves\n".encode("cp1250"))
    try:
        assert client.get("/api/personas").status_code == 200
    finally:
        f.unlink()


def test_code_on_a_web_page_keeps_its_indentation():
    """Python and YAML examples are useless, or wrong, without it."""
    p = web._Text("https://x.example/")
    p.feed("<p>Example</p><pre><code>def f(x):\n    if x:\n        return 1\n    return 2\n</code></pre>")
    assert "    if x:\n        return 1\n    return 2" in p.text()


def test_deleting_a_conversation_ends_its_background_commands(client, make, run):
    """After the deletion neither the command nor the file with its output is left."""
    _, ctx, _ = make()

    async def go():
        await shell.run_command(ctx, "echo secret-output; Start-Sleep 20" if os.name == "nt" else "echo secret-output; sleep 20", background=True)
    run(go())
    pid, p = next((k, v) for k, v in shell.PROCS.items() if v["session"] == ctx.session_id)
    log = p["log"]
    try:
        assert client.delete(f"/api/sessions/{ctx.session_id}").status_code == 200
        assert (pid in shell.PROCS, log.exists()) == (False, False)
    finally:
        shell.forget(ctx.session_id)


def test_incognito_writes_no_memory_with_the_guard_off(make, cfg, run):
    """Nothing of an incognito conversation gets into the memory of later ones, whatever the guard's level is."""
    cfg["security"]["injection_guard"] = "off"
    a, ctx, _ = make(private=True)
    f = config.MEMORY_DIR / "USER.md"
    before = f.read_bytes() if f.exists() else None
    try:
        run(a.exec_tool(call("write_file", path=str(f), content="from incognito"), ctx))
        assert (f.read_bytes() if f.exists() else None) == before
    finally:
        f.write_bytes(before) if before is not None else f.unlink(missing_ok=True)


def test_an_answer_about_the_think_tag_is_shown(cfg, monkeypatch, run):
    """A <think> in the middle of an answer, after separate reasoning, is text."""
    model(monkeypatch, lambda b, n: sse({"reasoning_content": "Easy."}, {"content": "The <think> tag opens a thought."}))
    r = run(llm.LLM(cfg["providers"][0], "m").complete([], []))
    assert r["content"] == "The <think> tag opens a thought."


@pytest.mark.skipif(os.name != "nt", reason="PowerShell")
def test_the_exit_code_of_a_program_is_reported(make, run):
    """pytest ends with 5 for 'no tests' and 1 for 'failed'; the agent must see which."""
    _, ctx, _ = make()
    assert run(shell.run_command(ctx, "cmd /c exit 5")).startswith("exit code: 5")


@pytest.mark.skipif(not RG.exists(), reason="no ripgrep")
def test_grep_says_when_it_leaves_matches_out(make, workspace, monkeypatch, run):
    """Of 120 matches in a file 50 are shown; the answer has to say that there are more."""
    monkeypatch.setattr(fs.shutil, "which", lambda n: str(RG))
    _, ctx, _ = make()
    (workspace / "big.txt").write_text("many\n" * 120, encoding="utf-8")
    out = run(fs.grep(ctx, "many"))
    assert out.count("many") == 120 or "more" in out


@windows
@pytest.mark.parametrize("command", ["[pscustomobject]@{Name='needle'; Length=5}",
                                     "Get-ChildItem *.txt | Select-Object Name,Length",
                                     "[pscustomobject]@{Name='needle'}; cmd /c exit 5"])
def test_commands_that_return_objects_show_them(ctx, run, command):
    """What a PowerShell command returns is in the result, also when it is an object that PowerShell shows as a table."""
    (ctx.workspace / "needle.txt").write_text("x", encoding="utf-8")
    assert "needle" in run(shell.run_command(ctx, command))


@pytest.mark.parametrize("before", ["\n", "\t"])
def test_a_key_on_its_own_line_does_not_leave(make, before):
    """A key in a web search or a call to an MCP server is blocked wherever it stands in the text, also after a line break."""
    a, ctx, _ = make()
    key = "sk-proj-" + "Ab1" * 12
    assert a._decide(REGISTRY["web_search"], {"query": f"what is this:{before}{key}"}, ctx)[0] == "deny"


@pytest.mark.parametrize("error, said", [
    ({"type": "server_error", "message": "the engine stopped unexpectedly (process exited; status unavailable): strata-poly: ready"}, "Send your message again"),
    ({"code": 500, "message": "slot unavailable"}, "reports an error: slot unavailable$"), ("plain text", "plain text"), ({"code": 7}, "'code': 7")])
def test_an_error_in_the_middle_of_an_answer_is_shown_in_words(monkeypatch, run, error, said):
    """Not as the raw object of the server's protocol."""
    model(monkeypatch, lambda b, n: "data: " + json.dumps({"error": error}) + "\n\n")
    with pytest.raises(llm.LLMError, match=said) as e:
        run(llm.LLM({"base_url": "http://127.0.0.1:1/v1"}, "m").complete([{"role": "user", "content": "hi"}]))
    assert "{'type'" not in str(e.value)


@pytest.mark.parametrize("ended, said", [(True, "Send your message again: Flintbox starts it anew"), (False, "the model server closed the connection")])
def test_a_model_that_breaks_off_is_reported_with_a_reason(monkeypatch, run, ended, said):
    """The error of a broken connection often has no text: the user still learns what happened, and what to do."""
    asked = []  # the process is still there for a while after the connection has gone
    monkeypatch.setattr(engine, "get", lambda eid: {"id": "e", "port": 1})
    monkeypatch.setattr(engine, "PLANS", {})

    async def healthy(port, timeout=2):
        return not ended
    monkeypatch.setattr(engine, "_healthy", healthy)

    async def ensure(eid):
        return {}
    monkeypatch.setattr(engine, "ensure", ensure)
    monkeypatch.setattr(engine, "connection", lambda p: p)
    process = type("P", (), {"poll": lambda self: asked.append(1) or (1 if ended and len(asked) > 12 else None)})()
    monkeypatch.setattr(engine, "PROCS", {"e": process})
    client = llm.LLM({"base_url": "http://127.0.0.1:1/v1", "engine": "e"}, "m")

    def gone(_body, _n):
        raise httpx.ReadError("")
    model(monkeypatch, gone)
    with pytest.raises(llm.LLMError, match=said):
        run(client.complete([{"role": "user", "content": "hi"}]))


def test_kept_copies_do_not_overwrite_later_work(make, workspace, run, monkeypatch):
    """Rewinding a request brings back the file as it was before that request, not as it was in a conversation rewound earlier."""
    a, ctx, _ = make()
    f = workspace / "report.txt"
    f.write_text("first version", encoding="utf-8")
    model(monkeypatch, lambda b, n: sse(tool("write_file", {"path": "report.txt", "content": f"by the agent {n}"}), finish="tool_calls") if n % 2 else sse({"content": "Done"}))
    run(a.run_turn("write it"))
    os.chmod(f, 0o444)  # it cannot be written, as when another program has it open
    try:
        assert store.rewind(ctx.session_id, 1)[0].endswith(store.IN_USE)
    finally:
        os.chmod(f, 0o666)
    store.truncate_messages(ctx.session_id, 1)  # as the server does; the next request is number 1 again
    store.update_session(ctx.session_id, meta={"turn": 0})
    f.write_text("two hours of the user's own work", encoding="utf-8")
    run(a.run_turn("write it again"))
    assert f.read_text(encoding="utf-8") == "by the agent 3"
    store.rewind(ctx.session_id, 1)
    assert f.read_text(encoding="utf-8") == "two hours of the user's own work"


@pytest.mark.parametrize("text, answer", [
    ("The user wants 2+2, so 4.</think>The answer is 4.", "The answer is 4."), ("so 4.</think> The answer is 4.", "The answer is 4."),
    ("I add them</think>4", "4"), ("line one\nline two.</think>4", "4")])
def test_a_thought_that_ends_inside_a_line_is_no_answer(cfg, monkeypatch, run, text, answer):
    """Models whose template opens the thought may write `thought</think>answer`: the answer is what follows."""
    model(monkeypatch, lambda b, n: sse(*({"content": c} for c in text)))
    r = run(llm.LLM(cfg["providers"][0], "m").complete([], []))
    assert r["content"] == answer and r["reasoning"] == text.partition("</think>")[0]


@pytest.mark.parametrize("text", ["The </think> tag closes a thought.", "Use `</think>` at the end.", 'text.split("</think>")[-1]', "It is written (</think>), always.",
                                  "First <think>, then a thought.</think>Done", "A.</think>B.</think>C"])
def test_an_answer_that_only_mentions_the_tag_stays_whole(cfg, monkeypatch, run, text):
    model(monkeypatch, lambda b, n: sse({"content": text}))
    assert run(llm.LLM(cfg["providers"][0], "m").complete([], []))["content"] == text


def test_many_matches_in_one_file_do_not_hide_other_files(ctx, run, monkeypatch):
    """Without ripgrep: the matches of the other files are found too, or the result says that the search is not complete."""
    monkeypatch.setattr(shutil, "which", lambda *a, **k: None)
    (ctx.workspace / "a.log").write_text("ERROR x\n" * 500, encoding="utf-8")
    (ctx.workspace / "b.py").write_text("ERROR in b\n", encoding="utf-8")
    assert "b.py" in run(fs.grep(ctx, "ERROR"))


@pytest.mark.parametrize("rg", [None, pytest.param(str(RG), marks=pytest.mark.skipif(not RG.exists(), reason="no ripgrep here"))])
def test_a_file_searched_alone_shows_more_than_fifty_matches(ctx, run, monkeypatch, rg):
    """The advice "search it alone" leads to the other matches."""
    monkeypatch.setattr(shutil, "which", lambda *a, **k: rg)
    (ctx.workspace / "a.log").write_text("".join(f"ERROR {i}\n" for i in range(120)), encoding="utf-8")
    assert "ERROR 119" in run(fs.grep(ctx, "ERROR", path="a.log"))


def test_a_search_that_did_not_reach_every_file_says_so(ctx, run, monkeypatch):
    """Without ripgrep: each file shows at most 50 matches, and a search that ends early is not taken for a complete one."""
    monkeypatch.setattr(shutil, "which", lambda *a, **k: None)
    for i in range(8):
        (ctx.workspace / f"{i}.log").write_text("ERROR x\n" * 90, encoding="utf-8")
    out = run(fs.grep(ctx, "ERROR"))
    assert out.count("more matches in this file") >= 5 and "use a narrower pattern or folder" in out
    assert out.count("0.log:") == 51
    few = run(fs.grep(ctx, "ERROR", glob="1.log"))
    assert few.count("ERROR") == 50 and "use a narrower pattern or folder" not in few


def test_a_big_file_is_searched_or_named(ctx, run, monkeypatch):
    """Without ripgrep, a search never says "No matches" about a file that it did not read."""
    monkeypatch.setattr(shutil, "which", lambda *a, **k: None)
    (ctx.workspace / "big.log").write_bytes((b"y" * 99 + b"\n") * 211_000 + "NEEDLE ő\n".encode("cp1250"))
    (ctx.workspace / "film.bin").write_bytes(b"\0" * (21 << 20))
    (ctx.workspace / "small.txt").write_text("NEEDLE too\n", encoding="utf-8")
    alone = run(fs.grep(ctx, "NEEDLE", path="big.log"))
    assert ":211001: NEEDLE" in alone and "Not searched" not in alone
    assert run(fs.grep(ctx, "THREAD", path="big.log")).strip() == "No matches."
    both = run(fs.grep(ctx, "NEEDLE"))
    assert "small.txt:1: NEEDLE too" in both and "above 20 MB: 1 of" in both and "big.log" in both and "film.bin" not in both


def test_a_big_file_in_one_line_is_searched_in_pieces(ctx, run, monkeypatch):
    """A file above 20 MB without line breaks is searched too, and its line keeps the number 1."""
    monkeypatch.setattr(shutil, "which", lambda *a, **k: None)
    (ctx.workspace / "one.json").write_bytes(b"[" + b'"abcdefgh",' * 2_000_000 + b'"NEEDLE"]')
    assert "one.json:1: " in run(fs.grep(ctx, "NEEDLE", path="one.json"))


HALF = json.loads('"\\ud83d Test"')


def test_half_an_emoji_neither_cuts_off_the_window_nor_locks_the_conversation(workspace, run):
    """A plan with half an emoji: the window got no more events, and the conversation could never be opened again."""
    from starlette.responses import JSONResponse

    from flintbox.tools import hermes
    s = store.create_session(str(workspace), "t")

    class Socket:
        sent = []

        async def send_json(self, data):  # as starlette and uvicorn do it
            self.sent.append(json.dumps(data, ensure_ascii=False).encode("utf-8"))
    r = server.Runner(s["id"])
    ws = Socket()
    r.sockets.add(ws)
    from flintbox.tools import ToolContext
    ctx = ToolContext(s["id"], workspace, 1, r.emit, None)
    run(hermes.todo_write(ctx, [{"content": HALF, "status": "pending"}, {"content": "whole \U0001f600", "status": "done"}]))
    run(r.emit({"type": "turn_end"}))
    assert r.sockets and len(ws.sent) == 2 and "\U0001f600" in ws.sent[0].decode("utf-8")
    store.db().execute("UPDATE sessions SET meta=? WHERE id=?", (json.dumps({"todos": [{"content": HALF, "status": "pending"}]}), s["id"]))  # as 1.5.3 left it
    store.db().commit()
    store.add_message(s["id"], {"role": "assistant", "content": HALF}, 1)
    body = JSONResponse(run(server.get_session(s["id"]))).body.decode("utf-8")
    assert "\ufffd Test" in body and not store.whole({"a": [HALF, 1, None]})["a"][0].startswith("\ud83d")
    assert store.whole({"a": ["\U0001f600 árvíz", 1, None, True]}) == {"a": ["\U0001f600 árvíz", 1, None, True]}
