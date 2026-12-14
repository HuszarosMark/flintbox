# PyInstaller spec – build with:  uv run pyinstaller packaging/flintbox.spec --noconfirm
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).parent
datas = [
    (str(ROOT / "flintbox" / "static"), "flintbox/static"),
    (str(ROOT / "flintbox" / "train_script.py"), "flintbox"),
    (str(ROOT / "packaging" / "flintbox.ico"), "."),
]
binaries, hidden = [], []
for pkg in ("webview", "ddgs", "mcp", "uvicorn", "clr_loader", "pythonnet", "lxml", "primp", "fake_useragent"):
    try:
        d, b, h = collect_all(pkg)
        datas += d; binaries += b; hidden += h
    except Exception:
        pass
hidden += collect_submodules("flintbox") + ["websockets", "httptools", "tkinter"]

a = Analysis([str(ROOT / "packaging" / "flintbox_desktop.py")], pathex=[str(ROOT)], binaries=binaries, datas=datas,
             hiddenimports=hidden, excludes=["torch", "transformers", "matplotlib", "PyQt5", "PyQt6", "PySide6"],
             noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Flintbox", icon=str(ROOT / "packaging" / "flintbox.ico"),
          console=False, upx=False, version=str(ROOT / "packaging" / "version.txt"))
coll = COLLECT(exe, a.binaries, a.datas, name="Flintbox", upx=False)
