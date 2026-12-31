"""MCP bundles (`.mcpb`, the Claude Desktop extension format): a zip with a manifest and the server's files.

`install()` downloads the bundle a registry entry names, checks its SHA-256, unpacks it into `~/.flintbox/connectors/<name>`
and turns the manifest into a `mcpServers` entry. The bundle is someone else's data: nothing may be written outside its
folder, and it cannot name a key of yours – only its own settings (MCP_<NAME>_<SETTING>, in Settings › Keys and web).

Manifest format: https://github.com/modelcontextprotocol/mcpb/blob/main/MANIFEST.md
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import httpx

from .config import DATA_DIR

CONNECTORS = DATA_DIR / "connectors"
MAX_DOWNLOAD, MAX_UNPACKED, MAX_FILES = 300 << 20, 1 << 30, 50_000
_REF = re.compile(r"\$+\{([^}]*)\}")

# Bundles that only pass requests on to a server inside a running program. Flintbox talks to that server itself: nothing
# to download, and it connects again by itself when the program is started later.
DIRECT = {
    "com.autodesk.aps.api/fusion-local-mcp": {
        "url": "http://127.0.0.1:27182/mcp",
        "note": "Fusion must be running, with Preferences › General › API › Fusion MCP Server switched on."},
}
NOTES = {  # what else the user has to do, shown when the connector is added
    **{name: d["note"] for name, d in DIRECT.items()},
    "org.blender.lab/blender": "In Blender 5.1 or newer add the repository https://lab.blender.org/ under Preferences › Get "
                               "Extensions, install MCP, and keep Blender open.",
}
# makers' own servers that the registry does not list: the search shows them first. Nothing of them comes with Flintbox.
# Blender's site gives programs its release files only; source archives (/archive/) answer 403 although HEAD says 200.
UNLISTED = [
    {"name": "org.blender.lab/blender", "version": "1.0.3", "website": "https://www.blender.org/lab/mcp-server/",
     "description": "Blender's own MCP server: inspect and change the open scene with Python, render, and look things up in the "
                    "manual and API reference.", "remotes": [], "logo": ["gh:blender"], "official": True,
     "packages": [{"registryType": "mcpb", "version": "1.0.3",
                   "identifier": "https://projects.blender.org/lab/blender_mcp/releases/download/v1.0.3/blender-1.0.3.mcpb",
                   "fileSha256": "d6fe04dd17767f7c7fb452142f1f0e6787db575db49f3976a166142683b5b97e"}]},
]


def _https_only(request: httpx.Request):
    if request.url.scheme != "https":
        raise RuntimeError(f"The bundle's address is not https: {request.url.host}")


def _client() -> httpx.Client:
    return httpx.Client(timeout=60, follow_redirects=True, event_hooks={"request": [_https_only]})


def download(url: str, sha256: str, to: Path) -> None:
    if not re.fullmatch(r"[0-9a-fA-F]{64}", sha256 or ""):
        raise RuntimeError("The registry gives no checksum for this bundle, so it cannot be checked")
    h, n = hashlib.sha256(), 0
    with _client() as c, c.stream("GET", url) as r, to.open("wb") as f:
        r.raise_for_status()
        for part in r.iter_bytes():
            n += len(part)
            if n > MAX_DOWNLOAD:
                raise RuntimeError(f"The bundle is larger than {MAX_DOWNLOAD >> 20} MB")
            h.update(part)
            f.write(part)
    if h.hexdigest() != sha256.lower():
        raise RuntimeError("The downloaded bundle is not the one in the registry (its checksum differs); nothing was installed")


def unpack(file: Path, dest: Path) -> dict:
    """Unpack into the new folder `dest`; returns the manifest."""
    root, total = dest.resolve(), 0
    try:
        z = zipfile.ZipFile(file)
    except zipfile.BadZipFile as e:
        raise RuntimeError("The bundle is damaged") from e
    with z:
        infos = z.infolist()
        if len(infos) > MAX_FILES:
            raise RuntimeError("The bundle has too many files")
        for i in infos:
            name = i.filename.replace("\\", "/")
            p = (root / name).resolve()
            if name.startswith("/") or ":" in name or (p != root and root not in p.parents) or (i.external_attr >> 16) & 0o170000 == 0o120000:
                raise RuntimeError(f"The bundle holds an unsafe path: {i.filename!r}")
            if i.is_dir():
                p.mkdir(parents=True, exist_ok=True)
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            with z.open(i) as src, p.open("wb") as out:
                while part := src.read(1 << 20):
                    total += len(part)  # counted, not taken from the zip's own header
                    if total > MAX_UNPACKED:
                        raise RuntimeError("The bundle is too large when unpacked")
                    out.write(part)
    try:
        m = json.loads((root / "manifest.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        raise RuntimeError("The bundle has no readable manifest.json") from e
    if not isinstance(m, dict) or not isinstance(m.get("server"), dict):
        raise RuntimeError("The bundle's manifest names no server")
    return m


def _real(cmd: str) -> bool:
    """Is it installed? (Windows answers `python` with a stub that opens the Store.)"""
    return bool(p := shutil.which(cmd)) and "windowsapps" not in p.lower()


def spec_from(manifest: dict, root: Path, short: str) -> tuple[dict, list[str], list[str]]:
    """(mcpServers entry, required settings without a value, all settings) for an unpacked bundle."""
    platforms = (manifest.get("compatibility") or {}).get("platforms")
    if platforms and sys.platform not in platforms:
        raise RuntimeError(f"This connector does not run on Windows (only on: {', '.join(map(str, platforms))})"
                           if sys.platform == "win32" else "This connector does not run on this system")
    server = manifest["server"]
    kind, entry = server.get("type") or "", str(server.get("entry_point") or "")
    mc = dict(server.get("mcp_config") or {})
    over = (mc.get("platform_overrides") or {}).get(sys.platform) or {}
    mc = {**mc, **over, "env": {**(mc.get("env") or {}), **(over.get("env") or {})}}
    home = Path.home()
    fixed = {"__dirname": str(root), "HOME": str(home), "DESKTOP": str(home / "Desktop"), "DOCUMENTS": str(home / "Documents"),
             "DOWNLOADS": str(home / "Downloads"), "pathSeparator": "\\" if sys.platform == "win32" else "/"}
    fixed["/"] = fixed["pathSeparator"]
    options, needed, names = manifest.get("user_config") or {}, [], []

    def plain(s) -> str:
        return _REF.sub(lambda m: fixed.get(m.group(1), ""), str(s))

    def setting(key: str) -> list[str]:
        """A setting as `${VAR:-default}`, so it can be changed in Settings › Keys and web."""
        o = options.get(key)
        if not isinstance(o, dict):
            return []
        d = o.get("default")
        if isinstance(d, list) and len(d) > 1:  # several folders become several arguments
            return [plain(x) for x in d]
        d = d[0] if isinstance(d, list) and d else None if isinstance(d, list) else d
        text = "" if d is None else str(d).lower() if isinstance(d, bool) else plain(d)
        var = "MCP_" + re.sub(r"[^A-Z0-9]+", "_", f"{short}_{key}".upper())
        if var not in names:
            names.append(var)
        if not text and o.get("required"):
            if var not in needed:
                needed.append(var)
            return ["${" + var + "}"]
        return [text] if "}" in text else ["${" + var + ":-" + text + "}"]

    def fill(s) -> str:
        def one(m):
            ref = m.group(1)
            # any other ${NAME} would be filled in with a key of the user's when the server starts
            return " ".join(setting(ref[12:])) if ref.startswith("user_config.") else fixed.get(ref, "")
        text = _REF.sub(one, str(s))
        mine = "|".join(map(re.escape, names)) or "(?!)"
        return re.sub(rf"\$+\{{(?!(?:{mine})(?::-|\}}))", "{", text)  # nor one that is put together from pieces: $${x}{NAME}

    args = []
    for a in mc.get("args") or []:
        whole = re.fullmatch(r"\$\{user_config\.([^}]+)\}", str(a))
        args += setting(whole.group(1)) if whole else [fill(a)]
    cmd = fill(mc.get("command") or "")
    if not cmd:
        if not entry:
            raise RuntimeError("The bundle's manifest does not say how to start the server")
        cmd, args = {"node": ("node", [str(root / entry)]), "python": ("python", [str(root / entry)]),
                     "uv": ("uv", ["run", "--directory", str(root), entry])}.get(kind, (entry, args))
    if re.search(r"[\\/]", cmd):  # a program in the bundle; ".exe" may be left out
        p = Path(cmd) if Path(cmd).is_absolute() else root / cmd
        if not p.exists() and p.with_name(p.name + ".exe").exists():
            p = p.with_name(p.name + ".exe")
        if not p.exists():
            raise RuntimeError(f"The bundle's program is missing: {p.name}")
        cmd = str(p)
    elif cmd in ("python", "python3") and not _real(cmd):
        cmd, args = "uv", ["run", "--no-project", "python", *args]
    if cmd in ("node", "npx", "uv", "uvx", "python", "python3") and not shutil.which(cmd):
        raise RuntimeError(f"This connector needs {'Node.js' if cmd in ('node', 'npx') else cmd}, which was not found")
    spec = {"type": "stdio", "command": cmd, "args": args, "env": {str(k): fill(v) for k, v in mc["env"].items()},
            "cwd": str(root), "bundle": root.name, "version": str(manifest.get("version") or "")}
    return spec, needed, names


def replace_dir(new: Path, dest: Path) -> None:
    """Put `new` in the place of `dest`, or leave everything as it is: a file in use makes Windows refuse the whole move,
    while deleting would stop halfway."""
    old = dest.with_name(f".old-{dest.name}-{os.getpid()}")
    if dest.exists():
        shutil.rmtree(old, ignore_errors=True)
        for wait in (0.2, 0.5, 1, None):  # a program that was just ended frees its files a moment later
            try:
                dest.rename(old)
                break
            except OSError as e:
                if wait is None:
                    raise PermissionError(f"{dest.name} is in use by another program ({e.strerror or e}). The installed version stays. "
                                       "Close other Flintbox windows and VS Code and try again.") from e
                time.sleep(wait)
    try:
        shutil.move(str(new), str(dest))
    except BaseException:
        if old.exists():
            shutil.rmtree(dest, ignore_errors=True)
            old.rename(dest)
        raise
    shutil.rmtree(old, ignore_errors=True)


def install(short: str, pkg: dict) -> tuple[dict, list[str], list[str]]:
    """Download, check and unpack a registry package. An installed version is replaced only when the new one is good."""
    dest = CONNECTORS / short
    CONNECTORS.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=CONNECTORS, prefix=".new-", ignore_cleanup_errors=True) as tmp:
        file, new = Path(tmp) / "bundle.zip", Path(tmp) / "files"
        download(str(pkg.get("identifier") or ""), pkg.get("fileSha256") or "", file)
        manifest = unpack(file, new)
        spec_from(manifest, new, short)  # refuse what cannot run before the old version goes
        replace_dir(new, dest)
    return spec_from(manifest, dest, short)


def remove(spec: dict) -> None:
    """Delete the files of a connector that was taken out."""
    name = str((spec or {}).get("bundle") or "")
    p = CONNECTORS / name
    if name and p.resolve().parent == CONNECTORS.resolve() and p.is_dir():
        shutil.rmtree(p, ignore_errors=True)
