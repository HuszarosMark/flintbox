"""One version everywhere: what the program, the installer, the extension, the lock file and the changelog say."""
import re
import tomllib
from pathlib import Path

import flintbox

ROOT = Path(__file__).parent.parent
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def found(file, pattern):
    m = re.search(pattern, (ROOT / file).read_text(encoding="utf-8"), re.M)
    assert m, f"no version in {file}"
    return m[1]


def test_every_file_has_the_same_version():
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    assert {
        "flintbox/__init__.py": flintbox.__version__,
        "packaging/flintbox.iss": found("packaging/flintbox.iss", r'#define AppVersion "([\d.]+)"'),
        "vscode/package.json": found("vscode/package.json", r'^\s*"version": "([\d.]+)"'),
        "bug_report.yml": found(".github/ISSUE_TEMPLATE/bug_report.yml", r"(\d+\.\d+\.\d+)"),
        "uv.lock": next(p["version"] for p in lock["package"] if p["name"] == "flintbox"),
    } == dict.fromkeys(["flintbox/__init__.py", "packaging/flintbox.iss", "vscode/package.json", "bug_report.yml", "uv.lock"], VERSION)


def test_the_changelog_knows_this_version_and_is_in_order():
    versions = re.findall(r"^## (\d+\.\d+\.\d+) – \d{4}-\d{2}-\d{2}$", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.M)
    assert versions[0] == VERSION
    numbers = [tuple(map(int, v.split("."))) for v in versions]
    assert numbers == sorted(set(numbers), reverse=True)


def test_every_program_has_a_manual_and_the_readme_links_it():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    pdfs = {p.name for p in (ROOT / "docs" / "manuals").glob("*.pdf")}
    assert len(pdfs) == 5 and all(p in readme for p in pdfs)


def test_links_in_the_documentation_lead_somewhere():
    dead = []
    for f in [ROOT / "README.md", ROOT / "SECURITY.md", ROOT / "CONTRIBUTING.md", ROOT / "CHANGELOG.md", *(ROOT / "docs").glob("*.md")]:
        for link in re.findall(r"\]\((?!https?:|mailto:|#|\.\./\.\./)([^)#\s]+)", f.read_text(encoding="utf-8")):
            if not (f.parent / link).exists():
                dead.append(f"{f.name}: {link}")
    assert not dead
