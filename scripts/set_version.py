"""Set the version of a release everywhere: python scripts/set_version.py 0.21.0

Changes the program, the installer, the VS Code extension, the lock file, the bug report form and the heading *Unreleased* of
the changelog. tests/test_release.py checks that they agree."""
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = {  # file -> the text around the version
    "pyproject.toml": r'(?m)^(version = ")[\d.]+(")',
    "flintbox/__init__.py": r'(?m)^(__version__ = ")[\d.]+(")',
    "packaging/flintbox.iss": r'(#define AppVersion ")[\d.]+(")',
    "vscode/package.json": r'(?m)^(\s*"version": ")[\d.]+(")',
    ".github/ISSUE_TEMPLATE/bug_report.yml": r"()\d+\.\d+\.\d+()",
    "uv.lock": r'(\[\[package\]\]\r?\nname = "flintbox"\r?\nversion = ")[\d.]+(")',
    "CHANGELOG.md": r"(?m)^(## )Unreleased()(?=\r?$)",
}


def main():
    if len(sys.argv) != 2 or not re.fullmatch(r"\d+\.\d+\.\d+", sys.argv[1]):
        sys.exit(__doc__)
    new, changed = sys.argv[1], {}
    for name, pattern in FILES.items():
        text = (ROOT / name).read_bytes().decode("utf-8")
        value = f"{new} – {time.strftime('%Y-%m-%d')}" if name == "CHANGELOG.md" else new
        changed[name], n = re.subn(pattern, lambda m, v=value: m[1] + v + m[2], text)
        if n != 1:
            sys.exit(f"{name}: expected one version, found {n}. Nothing was changed.")
    for name, text in changed.items():
        (ROOT / name).write_bytes(text.encode("utf-8"))
    print(f"Flintbox {new}: {len(changed)} files changed")


if __name__ == "__main__":
    main()
