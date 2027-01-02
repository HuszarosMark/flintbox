"""The file tools the agent uses: read, write, edit, list, glob, grep – and their undo checkpoints."""
import pytest

from flintbox import store
from flintbox.tools import ToolError, fs


def test_write_then_read_with_line_numbers(ctx, run):
    msg = run(fs.write_file(ctx, "src/hello.py", "print('hi')\nprint('bye')\n"))
    assert msg.startswith("Created")
    out = run(fs.read_file(ctx, "src/hello.py"))
    assert "    1\tprint('hi')" in out and "    2\tprint('bye')" in out


def test_read_with_offset_and_limit(ctx, run, workspace):
    (workspace / "big.txt").write_text("\n".join(f"line {i}" for i in range(1, 101)), encoding="utf-8")
    out = run(fs.read_file(ctx, "big.txt", offset=10, limit=5))
    assert "line 10" in out and "line 14" in out and "line 15" not in out
    assert "offset=15" in out


def test_read_missing_file_and_directory(ctx, run, workspace):
    with pytest.raises(ToolError):
        run(fs.read_file(ctx, "nope.txt"))
    with pytest.raises(ToolError):
        run(fs.read_file(ctx, "."))


def test_binary_file_is_not_dumped(ctx, run, workspace):
    (workspace / "x.bin").write_bytes(b"\0\1\2" * 10)
    assert run(fs.read_file(ctx, "x.bin")).startswith("[binary file")


def test_edit_replaces_exactly_one_match(ctx, run, workspace):
    (workspace / "a.txt").write_text("alpha beta gamma", encoding="utf-8")
    run(fs.edit_file(ctx, "a.txt", "beta", "BETA"))
    assert (workspace / "a.txt").read_text(encoding="utf-8") == "alpha BETA gamma"


def test_edit_refuses_ambiguous_or_missing_text(ctx, run, workspace):
    (workspace / "a.txt").write_text("x x", encoding="utf-8")
    with pytest.raises(ToolError):
        run(fs.edit_file(ctx, "a.txt", "x", "y"))
    with pytest.raises(ToolError):
        run(fs.edit_file(ctx, "a.txt", "zzz", "y"))
    run(fs.edit_file(ctx, "a.txt", "x", "y", replace_all=True))
    assert (workspace / "a.txt").read_text(encoding="utf-8") == "y y"


def test_changes_are_checkpointed_for_undo(ctx, run, workspace):
    (workspace / "a.txt").write_text("before", encoding="utf-8")
    run(fs.write_file(ctx, "a.txt", "after"))
    run(fs.write_file(ctx, "created.txt", "new"))
    store.rewind(ctx.session_id, ctx.turn)
    assert (workspace / "a.txt").read_text(encoding="utf-8") == "before"
    assert not (workspace / "created.txt").exists()


def test_list_glob_grep(ctx, run, workspace):
    (workspace / "pkg").mkdir()
    (workspace / "pkg" / "mod.py").write_text("def needle():\n    return 42\n", encoding="utf-8")
    (workspace / "notes.md").write_text("no match here", encoding="utf-8")
    (workspace / "node_modules").mkdir()
    (workspace / "node_modules" / "dep.py").write_text("def needle(): pass", encoding="utf-8")
    listing = run(fs.list_dir(ctx, "."))
    assert "pkg" in listing and "notes.md" in listing
    globbed = run(fs.glob_tool(ctx, "**/*.py"))
    assert "mod.py" in globbed and "node_modules" not in globbed
    found = run(fs.grep(ctx, "def needle"))
    assert "mod.py" in found and "node_modules" not in found


def test_edit_keeps_what_it_does_not_replace(ctx, workspace, run):
    """Line ends, spaces at line ends, a byte order mark and characters that do not show stay everywhere else."""
    f = workspace / "a.md"
    f.write_bytes("\ufeffone  \r\ntwo\r\nthree 👩\u200d🔧 x\r\nfour  \r\n".encode())
    run(fs.edit_file(ctx, "a.md", "one\ntwo", "1\n2"))
    run(fs.edit_file(ctx, "a.md", "three 👩🔧 x", "3"))  # as the model saw it
    assert f.read_bytes() == "\ufeff1\r\n2\r\n3\r\nfour  \r\n".encode()


def test_a_text_that_cannot_be_stored_leaves_the_file_alone(ctx, workspace, run):
    f = workspace / "a.txt"
    f.write_bytes("ár\n".encode("cp1250"))
    for call in (lambda: fs.write_file(ctx, "a.txt", "x \ud83d"), lambda: fs.edit_file(ctx, "a.txt", "r", "漢")):
        with pytest.raises(ToolError):
            run(call())
    assert f.read_bytes() == "ár\n".encode("cp1250")


@pytest.mark.parametrize("raw", [b"\xef\xbb\xbf" + "első sor\n".encode() + "árvíz\n".encode("cp1250"), "\ufeffsor\n".encode("utf-16-le") + b"\x00\xd8"])
def test_edit_does_not_destroy_bytes_of_another_encoding(ctx, workspace, run, raw):
    f = workspace / "log.txt"
    f.write_bytes(raw)
    with pytest.raises(ToolError, match="nothing was changed"):
        run(fs.edit_file(ctx, "log.txt", "sor", "SOR"))
    assert f.read_bytes() == raw


@pytest.mark.parametrize("enc", ["utf-8-sig", "utf-16", "utf-8"])
def test_edit_takes_a_real_replacement_character_for_what_it_is(ctx, workspace, run, enc):
    f = workspace / "a.txt"
    f.write_bytes("sor \ufffd ő\n".encode(enc))
    run(fs.edit_file(ctx, "a.txt", "sor", "SOR"))
    assert f.read_bytes() == "SOR \ufffd ő\n".encode(enc)
