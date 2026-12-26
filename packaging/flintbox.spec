# PyInstaller spec – build with:  uv run pyinstaller packaging/flintbox.spec --noconfirm
# One shared runtime folder, five programs: Flintbox.exe, Flintbox RAG.exe, Flintbox Data Prep.exe, Flintbox Model Builder.exe, Flintbox Serve.exe
import re
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).parent
PKG = ROOT / "packaging"
VERSION = re.search(r'^version = "(.+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M).group(1)
datas = [
    (str(ROOT / "flintbox" / "static"), "flintbox/static"),
    (str(ROOT / "flintbox" / "train_script.py"), "flintbox"),
    (str(ROOT / "flintbox" / "eval_script.py"), "flintbox"),
    (str(ROOT / "flintbox" / "machine_agent.py"), "flintbox"),
    (str(ROOT / "flintbox" / "build_script.py"), "flintbox"),
    (str(ROOT / "flintbox" / "probe_script.py"), "flintbox"),
    (str(ROOT / "flintbox" / "hf_export.py"), "flintbox"),
    (str(ROOT / "flintbox" / "textclean.py"), "flintbox"),
] + [(str(PKG / ico), ".") for ico in ("flintbox.ico", "flintbox-rag.ico", "flintbox-dataprep.ico", "flintbox-modelbuilder.ico", "flintbox-serve.ico")]
binaries, hidden = [], []
for pkg in ("webview", "ddgs", "mcp", "uvicorn", "clr_loader", "pythonnet", "lxml", "primp", "fake_useragent"):
    try:
        d, b, h = collect_all(pkg)
        datas += d; binaries += b; hidden += h
    except Exception:
        pass
hidden += collect_submodules("flintbox") + ["websockets", "httptools", "tkinter"]

a = Analysis([str(PKG / "flintbox_desktop.py")], pathex=[str(ROOT)], binaries=binaries, datas=datas,
             hiddenimports=hidden, excludes=["torch", "transformers", "matplotlib", "PyQt5", "PyQt6", "PySide6"],
             noarchive=False)
pyz = PYZ(a.pure)


def version_file(name: str, desc: str) -> str:
    v = tuple(int(x) for x in VERSION.split(".")[:3]) + (0,)
    out = Path(workpath) / f"version-{name}.txt"
    out.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={v}, prodvers={v}),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('FileDescription', '{desc}'),
    StringStruct('ProductName', 'Flintbox'),  # one product name for all (code signing policy)
    StringStruct('InternalName', '{name}'),
    StringStruct('FileVersion', '{VERSION}'),
    StringStruct('ProductVersion', '{VERSION}'),
    StringStruct('OriginalFilename', '{name}.exe')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])""", encoding="utf-8")
    return str(out)


PROGRAMS = [("Flintbox", "flintbox_desktop.py", "flintbox.ico", "Flintbox – local agent harness"),
            ("Flintbox RAG", "flintbox_rag.py", "flintbox-rag.ico", "Flintbox RAG – knowledge bases for local models"),
            ("Flintbox Data Prep", "flintbox_dataprep.py", "flintbox-dataprep.ico", "Flintbox Data Prep – training data from web sites and files"),
            ("Flintbox Model Builder", "flintbox_modelbuilder.py", "flintbox-modelbuilder.ico", "Flintbox Model Builder – adapt or build language models"),
            ("Flintbox Serve", "flintbox_serve.py", "flintbox-serve.ico", "Flintbox Serve – runs models for other computers")]
exes = []
for name, script, ico, desc in PROGRAMS:
    # same runtime + modules, only the entry script differs
    scripts = a.scripts[:-1] + [(Path(script).stem, str(PKG / script), "PYSOURCE")]
    exes.append(EXE(pyz, scripts, [], exclude_binaries=True, name=name, icon=str(PKG / ico),
                    console=False, upx=False, version=version_file(name, desc)))
coll = COLLECT(*exes, a.binaries, a.datas, name="Flintbox", upx=False)
