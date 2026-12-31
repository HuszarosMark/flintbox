"""cmdcheck: which shell commands may run without approval in Auto-edit (and YOLO with workspace file access)."""
from pathlib import Path

import pytest

from flintbox import cmdcheck

WS = Path("C:/proj") if __import__("os").name == "nt" else Path("/proj")


@pytest.mark.parametrize("command", [
    "Get-ChildItem",
    "python script.py",
    "git status",
    "git diff HEAD~1",
    "npm test",
    "pytest -q",
    "uv run pytest",
    "dir src",
    "cat README.md",
    "git show HEAD:config/editor.py",
    "git config user.name",
    "Get-Content .vscode/settings.json",
    "cat .git/config",
    ".venv/Scripts/python.exe run.py" if __import__("os").name == "nt" else ".venv/bin/python run.py",
])
def test_confined_commands_run_without_asking(command):
    assert cmdcheck.check(command, WS, WS) == (True, "")


@pytest.mark.parametrize("command, reason", [
    ("rm -r build", "deletes recursively"),
    ("Remove-Item -Recurse x", "deletes recursively"),
    ("pip install requests", "installs or removes software"),
    ("git push", "rewrites or publishes git history"),
    ("echo x > .git/hooks/pre-commit", "touches files or settings that other programs run by themselves"),
    ("git -C sub config core.hooksPath hooks", "touches files or settings that other programs run by themselves"),
    ("cat x > .git/hooks/pre-commit", "touches files or settings that other programs run by themselves"),
    ("Get-Content x | Set-Content .envrc", "touches files or settings that other programs run by themselves"),
    ("Set-Content .vscode/tasks.json x", "touches files or settings that other programs run by themselves"),
    ("curl http://example.com", "downloads from the network"),
    ("Stop-Process -Name x", "stops processes"),
    ("reg add HKCU\\x", "changes the registry"),
])
def test_risky_commands_ask_with_a_reason(command, reason):
    ok, why = cmdcheck.check(command, WS, WS)
    assert not ok
    assert reason in why


@pytest.mark.parametrize("command, fragment", [
    ("cat ../../secret", ".."),
    ("dir ~", "~"),
    ("echo $env:PATH", "$env:PATH"),
])
def test_paths_that_leave_the_folder_ask(command, fragment):
    ok, why = cmdcheck.check(command, WS, WS)
    assert not ok and fragment in why


def test_absolute_path_outside_the_folder_asks():
    outside = "C:\\Windows\\x" if __import__("os").name == "nt" else "/etc/passwd"
    ok, why = cmdcheck.check(f"type {outside}", WS, WS)
    assert not ok and "outside the working folder" in why


def test_absolute_path_inside_the_folder_is_fine():
    ok, _ = cmdcheck.check(f"type {WS / 'src' / 'a.py'}", WS, WS)
    assert ok


def test_working_directory_outside_the_folder_asks():
    ok, why = cmdcheck.check("dir", WS, WS.parent / "other")
    assert not ok and "outside" in why


@pytest.mark.skipif(__import__("os").name != "nt", reason="Windows")
@pytest.mark.parametrize("command", [
    "Set-Content /Users/Public/x.txt hi", "echo hi > /no-such-top/x.txt", "echo hi >/no-such-top/x.txt", 'echo hi >> "/no-such-top/x.txt"', "echo hi > /no-such-top", "cp a.txt /no-such-top/a.txt", "mkdir /data", "cat /Windows/win.ini",
    "Copy-Item a.txt -Destination /srv/www/a.txt", "cd /; del *.txt", "cd \\; del *.txt", "cd 'Q:'; del *.txt", "cd Q:; del *.txt", "Q:; del *.txt", "Set-Location -Path Q:",
    "del ${env:USERPROFILE}/x", "type ${HOME}/x", "Set-Content ${HOME}\\x hi", "Set-Content ([Environment]::GetFolderPath('Desktop') + '\\x.txt') hi"])
def test_other_spellings_of_places_outside_the_folder_ask(command):
    ok, why = cmdcheck.check(command, WS, WS)
    assert not ok and why


@pytest.mark.parametrize("command", [
    "findstr /s /i needle *.txt", "cmd /c dir", "msbuild app.sln /p:Configuration=Release /t:Build", "robocopy src dst /e /xd bin", 'rg "/api/users" src', "rg '/v1/chat' -n",
    "node build.js --base=/app/", "python run.py --route /items/list", "echo 'a / b'", "del /q old.txt", "copy /y a.txt b.txt", "npm run build -- --base /site/", "echo 1/2", "python run.py 2>/dev/null",
    "git log --format=%H", "dir /b", "Get-ChildItem -Filter *.py | ForEach-Object { $_.Name }", "python -c 'print(4 / 2)'", "echo a: b", "for ($i=0; $i -lt 3; $i++) { echo $i }"])
def test_options_and_texts_with_slashes_do_not_ask(command):
    assert cmdcheck.check(command, WS, WS) == (True, "")
