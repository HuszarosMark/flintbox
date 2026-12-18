"""Write build/dist/Flintbox/THIRD-PARTY-NOTICES.txt and LICENSE.txt: Flintbox's own licence, then the licence of every
component the installer ships – the Python runtime and libraries frozen by PyInstaller, and the bundled tools.

Run by build.ps1 after vendor.ps1, with the project's environment (uv run python packaging/notices.py).
"""
from __future__ import annotations

import re
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "build" / "dist" / "Flintbox"
TOOLS = DIST / "tools"
RULE = "=" * 100

# Bundled tools: name, version source, licence, where its licence text is in the install, where its source is.
TOOLS_INFO = [
    ("uv", "Astral Software Inc.", "MIT OR Apache-2.0", "tools/uv/LICENSE-MIT, tools/uv/LICENSE-APACHE",
     "https://github.com/astral-sh/uv"),
    ("MinGit (Git for Windows)", "the Git and Git for Windows contributors", "GPL-2.0 (Git), various (bundled parts)",
     "tools/git/LICENSE.txt, tools/git/usr/share/licenses, tools/git/ucrt64/share/licenses",
     "https://github.com/git-for-windows/git – the complete corresponding source of the bundled release is published "
     "with that release (tag {git}) at https://github.com/git-for-windows/git/releases/tag/{git}. Flintbox ships the "
     "unmodified MinGit build."),
    ("Node.js", "Node.js contributors and the OpenJS Foundation", "MIT (and the licences listed in its LICENSE file)",
     "tools/node/LICENSE", "https://github.com/nodejs/node"),
    ("ripgrep", "Andrew Gallant", "MIT OR Unlicense", "tools/rg/LICENSE-MIT, tools/rg/UNLICENSE",
     "https://github.com/BurntSushi/ripgrep"),
    ("llama.cpp (binaries and GGUF converters, gguf-py)", "The ggml authors", "MIT",
     "tools/llama.cpp/LICENSE, tools/llama.cpp-convert/LICENSE, tools/llama.cpp-convert/gguf-py/LICENSE "
     "(the binaries also include LLVM OpenMP: tools/llama.cpp/LICENSE-LLVM-OpenMP)",
     "https://github.com/ggml-org/llama.cpp"),
]


def runtime_dists() -> list[metadata.Distribution]:
    """Flintbox's runtime dependencies and theirs (what PyInstaller freezes), without the build tools."""
    seen: dict[str, metadata.Distribution] = {}
    todo = ["flintbox"]
    while todo:
        name = re.split(r"[\s;\[<>=!~]", todo.pop(), maxsplit=1)[0].lower().replace("_", "-")
        if not name or name in seen:
            continue
        try:
            d = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue  # optional extra that is not installed
        seen[name] = d
        for req in d.requires or []:
            if "extra ==" in req and name != "uvicorn":  # extras are not installed, except uvicorn[standard]
                continue
            if "sys_platform" in req and "win32" not in req and "!=" not in req:
                continue
            todo.append(req)
    seen.pop("flintbox", None)
    return sorted(seen.values(), key=lambda d: d.metadata["Name"].lower())


def licence_of(d: metadata.Distribution) -> str:
    m = d.metadata
    lic = m.get("License-Expression") or ""
    if not lic:
        lic = (m.get("License") or "").strip().splitlines()[0] if (m.get("License") or "").strip() else ""
        if len(lic) > 80 or not lic:
            cls = [c.split("::")[-1].strip() for c in m.get_all("Classifier") or [] if c.startswith("License ::")]
            lic = ", ".join(cls) or lic[:80] or "see the licence text below"
    return lic


def licence_texts(d: metadata.Distribution) -> list[tuple[str, str]]:
    out = []
    for f in d.files or []:
        n = f.name.lower()
        if (n.startswith(("license", "licence", "copying", "notice", "authors")) or "/licenses/" in str(f).replace("\\", "/")) \
                and ".dist-info" in str(f):
            p = Path(f.locate())
            if p.is_file() and p.stat().st_size < 200_000:
                out.append((f.name, p.read_text(encoding="utf-8", errors="replace").strip()))
    return out


def main():
    git = next((m.group(1) for m in [re.search(r'git\s*=\s*"([^"]+)"', (ROOT / "packaging" / "vendor.ps1").read_text())] if m), "")
    lines = ["Flintbox – third-party notices", RULE,
             "Flintbox itself is licensed under the MIT License (LICENSE.txt). The installer also contains the software",
             "listed below, each under its own licence. Nothing below is modified by Flintbox unless noted.", ""]
    lines += ["BUNDLED TOOLS (folder tools\\)", RULE]
    for name, who, lic, where, src in TOOLS_INFO:
        lines += [f"{name}", f"  Copyright: {who}", f"  Licence:   {lic}", f"  Licence text in the install: {where}",
                  f"  Source:    {src.format(git=git)}", ""]
    py = Path(sys.base_prefix) / "LICENSE.txt"
    lines += ["PYTHON RUNTIME (folder _internal\\)", RULE,
              f"Python {sys.version.split()[0]} – Python Software Foundation License. https://www.python.org", ""]
    if py.exists():
        lines += [py.read_text(encoding="utf-8", errors="replace").strip(), ""]
    lines += ["PYTHON LIBRARIES (folder _internal\\)", RULE]
    dists = runtime_dists()
    for d in dists:
        lines.append(f"- {d.metadata['Name']} {d.version} – {licence_of(d)}")
    lines.append("")
    for d in dists:
        texts = licence_texts(d)
        lines += [RULE, f"{d.metadata['Name']} {d.version} – {licence_of(d)}",
                  f"Home: {d.metadata.get('Home-page') or next((u.split(',', 1)[-1].strip() for u in d.metadata.get_all('Project-URL') or []), '')}", ""]
        lines += [f"--- {n} ---\n{t}\n" for n, t in texts] or ["(no licence file in the package; licence as stated above)", ""]
    DIST.mkdir(parents=True, exist_ok=True)
    (DIST / "THIRD-PARTY-NOTICES.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (DIST / "LICENSE.txt").write_text((ROOT / "LICENSE").read_text(encoding="utf-8"), encoding="utf-8")
    print(f"THIRD-PARTY-NOTICES.txt: {len(dists)} Python libraries, {len(TOOLS_INFO)} tools")


if __name__ == "__main__":
    main()
