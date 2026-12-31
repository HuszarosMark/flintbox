"""Decides whether a shell command stays inside the working folder, so Auto-edit can run it without asking.

This is a guard rail, not a sandbox: a command can always do more than its text shows (a script it runs can write
anywhere). It catches the common ways a command reaches outside the folder or does something hard to undo, and
those still need the user's approval.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

# Things that are risky wherever they run: hard to undo, system-wide, networked installs, or elevation.
_OPT = r"(?:\s+-\S+(?:\s+[^-\s]\S*)?)*"  # options between a program and its command: git -C sub push
_BY_ITSELF = "touches files or settings that other programs run by themselves"
_JUST_READS = re.compile(r"\s*(?:cat|type|gc|get-content|ls|dir|gci|get-childitem|test-path|rg|grep|select-string|sls|more)\s[^>|;&\n(]*$", re.I)
_RISKY = [
    (r"\b(remove-item|ri|rm|rmdir|rd|del|erase)\b[^|;&\n]*(-r(?:ec?|ecu\w*)?\b|-rf\b|-fr\b|/s\b)", "deletes recursively"),
    (r"\bformat-volume\b|(?:^|[|;&(\n]\s*|/c\s+)format(?:\.com)?\s+[a-z]:|\bdiskpart\b|\bclear-disk\b|\binitialize-disk\b|\bbcdedit\b|\bcipher\b\s+/w", "changes disks"),
    (r"\b(shutdown|restart-computer|stop-computer|logoff)\b", "shuts down or restarts"),
    (r"\breg(\.exe)?\s+(add|delete|import|load)\b|\b(set|new|remove)-itemproperty\b|\bhk(lm|cu|cr|u)\b[:\\]", "changes the registry"),
    (r"\bset-executionpolicy\b|\bsetx\b|\[environment\]::setenvironmentvariable", "changes system or user settings"),
    (r"-verb\s+runas\b|\bsudo\b|\brunas\b|\bgsudo\b", "asks for administrator rights"),
    (r"\b(stop-process|taskkill|kill|pkill|killall|spps)\b", "stops processes"),
    (r"\b(schtasks|sc(\.exe)?\s+(create|delete|config|stop)|new-service|set-service|remove-service|register-scheduledtask)\b",
     "changes services or scheduled tasks"),
    (r"\b(pip[\d.]*|uv\s+pip|npm|pnpm|yarn|winget|choco|scoop|cargo|gem|conda|uv\s+tool)(?:\.exe|\.cmd)?" + _OPT + r"\s+(install|i|ci|add|uninstall|remove)\b"
     r"|\buv\s+add\b|\bpython\S*\s+-m\s+pip" + _OPT + r"\s+(install|uninstall)\b", "installs or removes software"),
    (r"\b(invoke-webrequest|iwr|invoke-restmethod|irm|curl|wget|start-bitstransfer|certutil\s+-urlcache)\b", "downloads from the network"),
    (r"\b(invoke-expression|iex)\b|(?:pwsh|powershell)(?:\.exe)?\b[^|;\n]*\s-e(?:c|nc\w*)?\s|frombase64string", "runs code built from text"),
    (r"(?:^|[\s\"'=(])//[\w.-]+/", "uses a network path"),
    (r"\bgit(?:\.exe)?" + _OPT + r"\s+(push|reset\b[^|;&\n]*\s--hard|clean\b|checkout\s+(?:--|-f\b|\.(?:\s|$))|restore\b|rebase\b|filter-branch|reflog\s+expire|gc\b)", "rewrites or publishes git history"),
    (r"\.git[\\/](?:hooks|config|info)\b|\.(?:husky|vscode|idea|claude|cursor|devcontainer)[\\/]|\.pre-commit-config\.ya?ml\b|\.envrc\b|(?<![\w-])\.?mcp\.json\b"
     r"|\bgit(?:\s+-\S+(?:\s+[^-\s]\S*)?)*\s+config\s[^|;&\n]*(?:hookspath|fsmonitor|sshcommand|\balias\.|\bfilter\.|editor|pager)",
     _BY_ITSELF),
    (r"\b(set-acl|icacls|takeown|attrib\s+[-+][shr])\b", "changes file permissions"),
]
_RISKY = [(re.compile(p, re.I), why) for p, why in _RISKY]

# Absolute Windows paths (C:\..., C:/...), UNC paths, and home/environment shortcuts.
_ABS = re.compile(r"""(?<![\w])(?:[A-Za-z]:[\\/][^\s"'`|;&<>,)]*|\\\\[^\s"'`|;&<>]+)""")
_QUOTED = re.compile(r"""(["'])([A-Za-z]:[\\/].*?)\1""")  # a path with spaces: the first word alone could look like the folder itself
_ROOTED = re.compile(r"""(?:^|[\s"'=(])(\\(?![\\\s"'])[^\s"'`|;&<>,)]*)""")  # \Users\Public: from the root of the drive
_HOME = re.compile(r"(?:^|[\s\"'(=])(~[\\/]|~(?=[\s;|&)\"']|$)|\$home\b|\$profile\b|\$env:\w+|%\w+%)", re.I)
_BRACED = re.compile(r"\$\{(env:\w+|home|profile)\}", re.I)  # ${HOME} is $HOME
_LOOKED_UP = re.compile(r"\bgetfolderpath\b|\bspecialfolder\b|\bgettemp(?:path|filename)\b|\bnew-temporaryfile\b|\bgetpathroot\b", re.I)
# /Users/Public, /tmp/x: Windows takes them from the root of the drive. An option (/c, /p:Name=x) is none, and a text such as
# "/api/users" only when it is written to or gone to, or when there is such a folder.
_SLASHED = re.compile(r"""(?:^|[\s"'=(>;|&])(/(?!/)[^\s"'`|;&<>,)/:]+(?:/[^\s"'`|;&<>,)]*)?)""")
_GOES_TO = re.compile(r"""(?:>\s*|\b(?:cd|chdir|sl|pushd|set-location|push-location|mkdir|md|ni|new-item|sc|set-content|ac|add-content|out-file|tee|cp|copy|copy-item|cpi|mv|move|move-item|mi"""
                      r"""|del|erase|rm|remove-item|ri|touch)\b[^|;&\n]*?|-(?:path|literalpath|destination|filepath|outfile)\s+)["']?$""", re.I)
_TOP = re.compile(r"""(?:^|[;|&({\n])\s*(?!echo\b|write-)[A-Za-z][\w-]*(?:\s+-\w+)*\s+["']?([\\/]|[A-Za-z]:)["']?(?=[\s;|&)]|$)""")  # cd /  del \  dir D:
_DRIVE = re.compile(r"(?:^|[;|&({\n])\s*([A-Za-z]:)(?=\s*(?:[;|&)\n]|$))")  # D:; del *.txt


def _inside(p: Path, root: Path) -> bool:
    try:
        p.resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False


def check(command: str, workspace: Path, cwd: Path | None = None) -> tuple[bool, str]:
    """(True, "") if the command looks confined to `workspace`; otherwise (False, why it needs approval)."""
    if cwd is not None and not _inside(cwd, workspace):
        return False, "runs outside the working folder"
    for rx, why in _RISKY:
        if why is _BY_ITSELF and _JUST_READS.match(command):
            continue
        if rx.search(command):
            return False, why
    for m in _QUOTED.finditer(command):
        if not _inside(Path(m.group(2)), workspace):
            return False, f"uses a path outside the working folder ({m.group(2)[:120]})"
    command = _BRACED.sub(lambda m: "$" + m.group(1), command)
    if _LOOKED_UP.search(command):
        return False, "looks up a folder outside the working folder"
    if os.name == "nt":
        root = workspace.drive + "\\"
        for m in [*_TOP.finditer(command), *_DRIVE.finditer(command)]:
            if m.group(1)[0] in "\\/" or m.group(1).lower() != workspace.drive.lower():
                return False, f"uses a drive or its top folder ({m.group(1)})"
        for m in _SLASHED.finditer(command):
            first = m.group(1)[1:].split("/")[0]
            deep = "/" in m.group(1)[1:]
            if m.group(1) == "/dev/null":
                continue
            if (_GOES_TO.search(command[:m.start(1)]) and (deep or len(first) > 2) or deep and Path(root + first).exists()) \
                    and not _inside(Path(root + m.group(1)[1:]), workspace):
                return False, f"uses a path outside the working folder ({m.group(1)[:120]})"
        for m in _ROOTED.finditer(command):
            p = Path(m.group(1))
            if len(p.parts) > 1 and (Path(workspace.drive + "\\") / p.parts[1]).exists() and not _inside(Path(workspace.drive + m.group(1)), workspace):
                return False, f"uses a path outside the working folder ({m.group(1)[:120]})"
    for m in _ABS.finditer(command):
        raw = m.group(0).rstrip(".:")
        if raw.startswith("\\\\"):
            return False, "uses a network path"
        if not _inside(Path(raw), workspace):
            return False, f"uses a path outside the working folder ({raw})"
    for m in _HOME.finditer(command):
        token = m.group(1)
        if token.lower() == "$profile":
            return False, "uses $PROFILE, a file outside the working folder that runs by itself"
        if token.lower().startswith("$env:"):
            # `$env:NAME = "x"` only sets a variable for this command; reading one as a path may leave the folder.
            if command[m.end():].lstrip().startswith("="):
                continue
            return False, f"uses {token}, which may point outside the working folder"
        expanded = os.path.expandvars(os.path.expanduser("~" + token[5:] if token.lower() == "$home" else token))
        if not _inside(Path(expanded), workspace):
            return False, f"uses {token}, a location outside the working folder"
    ups = max((len(re.findall(r"\.\.(?=[\\/]|$)", tok)) for tok in re.split(r"[\s\"'`|;&<>()=]+", command)), default=0)
    if ups:
        base = cwd if cwd is not None else workspace
        try:
            depth = len(base.resolve().relative_to(workspace.resolve()).parts)
        except ValueError:
            depth = 0
        if ups > depth:
            return False, "goes up out of the working folder (..)"
    return True, ""
