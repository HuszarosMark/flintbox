"""Flintbox desktop shell: runs the FastAPI server in-process and shows it in a native window (Edge WebView2)."""
from __future__ import annotations

import contextlib
import logging
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path


def _hide_child_consoles():
    """In a windowed (no-console) build every child process (PowerShell, git, uvx…) would flash a console
    window. Add CREATE_NO_WINDOW to every Popen unless the caller chose its own flags."""
    if os.name != "nt":
        return
    orig = subprocess.Popen.__init__

    def init(self, *a, **kw):
        if not kw.get("creationflags"):
            kw["creationflags"] = subprocess.CREATE_NO_WINDOW
        orig(self, *a, **kw)

    subprocess.Popen.__init__ = init


def _redirect_output(data_dir: Path, name: str | None = None):
    """A --windowed exe has no stdout/stderr; send them to a rotating-ish log file."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    logs = data_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    app = os.environ.get("FLINTBOX_APP", "core")
    name = name or ("flintbox.log" if app == "core" else f"flintbox-{app}.log")
    f = open(logs / name, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or f
    sys.stderr = sys.stderr or f


_JOB = None


def _bind_children_to_lifetime():
    """Put this process in a Windows job object with KILL_ON_JOB_CLOSE: when the app exits (even if it
    crashes) every MCP server, background shell and training job it started is terminated too."""
    global _JOB
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        job = k.CreateJobObjectW(None, None)

        class BASIC(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class IO(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in ("r", "w", "o", "rb", "wb", "ob")]

        class EXT(ctypes.Structure):
            _fields_ = [("Basic", BASIC), ("Io", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        info = EXT()
        info.Basic.LimitFlags = 0x2000 | 0x800  # KILL_ON_JOB_CLOSE | BREAKAWAY_OK
        k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
        if k.AssignProcessToJobObject(job, k.GetCurrentProcess()):
            _JOB = job
    except Exception:
        logging.getLogger("flintbox.desktop").exception("job object setup failed")


def _icon(app: str) -> str | None:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent.parent))
    name = "flintbox.ico" if app == "core" else f"flintbox-{app}.ico"
    for p in (base / name, base / "packaging" / name, base / "flintbox.ico"):
        if p.exists():
            return str(p)
    return None


def _free_port(preferred: int) -> int:
    for port in [preferred, *range(preferred + 1, preferred + 20)]:
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _take_port(preferred: int) -> socket.socket:
    """A port on this computer that is ours from now on. Looking for a free one and taking it a moment later leaves time for a program of
    another account, which the window would then give the access token to."""
    for port in [*range(preferred, preferred + 20), 0]:
        s = socket.socket()
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # Windows: nobody can share it
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            s.bind(("127.0.0.1", port))
            s.listen(128)
            return s
        except OSError:
            s.close()
    raise OSError("no free port")


_here = urllib.request.build_opener(urllib.request.ProxyHandler({})).open  # this computer is never asked through the system's proxy


def _wait_ready(url: str, timeout: float = 30, server=None) -> bool:
    """server: the server of this program; only when it runs is anything sent to its port."""
    from . import auth
    end = time.time() + timeout
    while time.time() < end:
        if server and not server.started:
            if server.over:
                return False
            time.sleep(0.05)
            continue
        try:
            req = urllib.request.Request(url + "/api/config", headers=auth.headers())
            with _here(req, timeout=2) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.15)
    return False


SPLASH = """<!doctype html><html><body style="margin:0;height:100vh;display:grid;place-items:center;
background:#1b1b1d;color:#a9a9ad;font:14px system-ui,'Segoe UI',sans-serif">
<div style="text-align:center"><div style="font-size:28px;color:#e8e8ea;font-weight:600;margin-bottom:8px">Flintbox</div>
Starting…</div></body></html>"""


_MUTEX = None


def _already_running(app: str, title: str, data_dir: Path) -> bool:
    """One window per program (per data folder): a second start brings the running window to the front."""
    global _MUTEX
    if os.name != "nt":
        return False
    try:
        import ctypes
        import hashlib

        k, u = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.windll.user32
        k.CreateMutexW.restype = ctypes.c_void_p
        k.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        tag = hashlib.sha1(str(data_dir).lower().encode()).hexdigest()[:10]
        _MUTEX = k.CreateMutexW(None, False, f"Local\\Flintbox.{app}.{tag}")
        if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
            return False
        hwnd = u.FindWindowW(None, title)
        if hwnd:
            u.ShowWindow(hwnd, 9)  # SW_RESTORE
            u.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


def _app_id(app: str):
    """Own taskbar group per program (matches the AppUserModelID of the Start-menu shortcuts)."""
    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"Flintbox.{app}")
        except Exception:
            pass


def _arg(name: str, default: str = "") -> str:
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv and sys.argv.index(name) + 1 < len(sys.argv) else default


def headless():
    """`<any Flintbox exe> --headless --port N [--parent-pid P]`: the agent server without a window, for the VS Code
    extension. No single-instance lock (one server per VS Code window); exits when the parent process is gone, or when the
    installer writes the file headless-stop: it has no window that Setup could close, and its files cannot be replaced while
    it runs."""
    from . import apps, bundled
    from .config import DATA_DIR

    apps.set_app("core")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    _redirect_output(DATA_DIR, "flintbox-headless.log")
    _hide_child_consoles()
    bundled.setup_path()
    _bind_children_to_lifetime()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    import uvicorn

    from . import server as srv
    from . import share

    share.AVAILABLE = False  # the Flintbox window shares the models; two programs cannot have the same port
    port = int(_arg("--port", "0")) or _free_port(7895)
    parent = int(_arg("--parent-pid", "0"))
    server = uvicorn.Server(uvicorn.Config(srv.app, host="127.0.0.1", port=port, log_level="warning", log_config=None,
                                           timeout_graceful_shutdown=5))
    here, stop, born = _headless_mark(DATA_DIR), DATA_DIR / "headless-stop", time.time()

    def watch():
        while not server.should_exit:
            if parent and not _pid_alive(parent) or _newer(stop, born):
                server.should_exit = True
                break
            time.sleep(1)
    threading.Thread(target=watch, daemon=True, name="flintbox-parent-watch").start()
    print(f"FLINTBOX_SERVER_READY http://127.0.0.1:{port}", flush=True)
    try:
        server.run()
    finally:
        with contextlib.suppress(OSError):
            here.unlink()
        os._exit(0)


def _headless_mark(folder: Path) -> Path:
    """A file for as long as this server runs: the installer waits until they are gone."""
    d = folder / "headless"
    d.mkdir(parents=True, exist_ok=True)
    for f in d.iterdir():  # of servers that were killed
        if f.name.isdigit() and not _pid_alive(int(f.name)):
            with contextlib.suppress(OSError):
                f.unlink()
    mine = d / str(os.getpid())
    if sys.platform == "win32":  # Windows deletes it when this process ends, also when VS Code kills it
        _headless_mark.open = os.open(mine, os.O_CREAT | os.O_RDWR | os.O_TEMPORARY)
    else:
        mine.touch()
    return mine


def _newer(f: Path, t: float) -> bool:
    try:
        return f.stat().st_mtime > t
    except OSError:
        return False


def serve_background():
    """`Flintbox Serve.exe --server`: the model server without a window. It keeps running when the window is closed; the
    window (or --stop, or the end of the Windows session) ends it. A second one ends at once."""
    from . import apps, bundled, serve
    from .config import DATA_DIR

    apps.set_app("serve")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    # before anything else: two that start at the same time must not both write where they are
    if serve.active_elsewhere() or not serve.take_lock(2):
        return
    (serve.DIR / "serve.json").unlink(missing_ok=True)  # of the server before this one
    _redirect_output(DATA_DIR)
    _hide_child_consoles()
    bundled.setup_path()
    _bind_children_to_lifetime()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    import uvicorn

    from . import serve_api
    from . import server as srv

    sock = _take_port(int(os.environ.get("FLINTBOX_PORT", apps.APPS["serve"]["port"])))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(srv.app, host="127.0.0.1", port=port, log_level="warning", log_config=None,
                                           timeout_graceful_shutdown=5))
    serve_api.QUIT = lambda: setattr(server, "should_exit", True)
    serve.write_state(port)
    try:
        server.run(sockets=[sock])
    finally:
        os._exit(0)


def _serve_url(timeout: float = 0) -> str | None:
    """Where the background server's page is, waiting for its start if asked to."""
    from . import serve
    end = time.time() + timeout
    while True:
        st = serve.read_state()
        if st and _wait_ready(f"http://127.0.0.1:{st['port']}", 1):
            return f"http://127.0.0.1:{st['port']}"
        if time.time() >= end:
            return None
        time.sleep(0.2)


def serve_start() -> str | None:
    """Make sure the background server runs."""
    from . import apps, serve
    url = _serve_url()
    if url:
        return url
    if not serve.active_elsewhere():
        apps.start_detached(serve.command())
    return _serve_url(40)


def serve_stop(timeout: float = 15) -> int:
    """`--stop`: used by the installer, which cannot replace the files of a running program.
    0: it did not run, 10: stopped, 1: it runs and could not be stopped."""
    from . import auth, serve
    st = serve.read_state()
    if not st:
        return 0
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{st['port']}/api/serve/quit", method="POST", headers=auth.headers())
        _here(req, timeout=5).close()
    except OSError:
        return 1
    end = time.time() + timeout
    while time.time() < end and _pid_alive(st["pid"]):
        time.sleep(0.2)
    return 1 if _pid_alive(st["pid"]) else 10


def _pid_alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def main(app: str | None = None):
    if "--headless" in sys.argv:
        return headless()
    if app is None and "--app" in sys.argv:
        i = sys.argv.index("--app")
        app = sys.argv[i + 1] if i + 1 < len(sys.argv) else None
    from . import apps

    apps.set_app(app or os.environ.get("FLINTBOX_APP", "core"))
    if apps.APP == "serve" and "--server" in sys.argv:
        return serve_background()
    if apps.APP == "serve" and "--stop" in sys.argv:
        raise SystemExit(serve_stop())
    app, spec = apps.APP, apps.APPS[apps.APP]
    from .config import DATA_DIR

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if _already_running(app, spec["name"], DATA_DIR):
        return
    _redirect_output(DATA_DIR, "flintbox-serve-window.log" if app == "serve" else None)
    _hide_child_consoles()
    from . import bundled
    bundled.setup_path()  # uv, git, node, rg shipped with the installer
    if app != "serve":  # there the server is a process of its own that stays
        _bind_children_to_lifetime()
    _app_id(app)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

    import webview

    server = url = None
    if app != "serve":
        import uvicorn

        from . import server as srv

        sock = _take_port(int(os.environ.get("FLINTBOX_PORT", spec["port"])))
        port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        server = uvicorn.Server(uvicorn.Config(srv.app, host="127.0.0.1", port=port, log_level="warning", log_config=None,
                                               timeout_graceful_shutdown=1))
        server.over = False

        def run():
            try:
                server.run(sockets=[sock])
            finally:
                server.over, server.started = True, False
        serving = threading.Thread(target=run, daemon=True, name="flintbox-server")
        serving.start()

    splash = SPLASH.replace(">Flintbox<", f">{spec['name']}<")
    window = webview.create_window(spec["name"], html=splash, width=1320, height=860, min_size=(900, 600),
                                   background_color="#1b1b1d", text_select=True)

    def pick_folder(initial: str):
        r = window.create_file_dialog(webview.FileDialog.FOLDER, directory=initial or str(Path.home()))
        return r[0] if r else ""

    def pick_files(initial: str):
        return window.create_file_dialog(webview.FileDialog.OPEN, directory=initial or str(Path.home()),
                                         allow_multiple=True) or []

    if server:
        srv.FOLDER_PICKER = pick_folder
        srv.FILES_PICKER = pick_files

    def boot():
        nonlocal url
        if not server:
            try:
                url = serve_start()
            except OSError:
                logging.getLogger("flintbox.desktop").exception("the background server could not be started")
        if url and _wait_ready(url, server=server):
            from urllib.parse import quote

            from . import auth
            window.load_url(f"{url}/auth?token={quote(auth.token())}")  # sets the page's HttpOnly cookie
        else:
            window.load_html(splash.replace("Starting…", f"The server did not start. Log: {DATA_DIR / 'logs'}"))

    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    webview.settings["ALLOW_DOWNLOADS"] = True
    try:
        webview.start(boot, private_mode=False, storage_path=str(DATA_DIR / ("webview" if app == "core" else f"webview-{app}")),
                     icon=_icon(app))
    finally:
        if server:
            from . import rented, train
            server.should_exit = True
            # a training stopped a moment ago must end on its rented machine too, or it goes on and is paid for; one inside
            # WSL does not end with this program
            serving.join(12 if rented.unsettled() or train.in_wsl() else 0.3)
        os._exit(0)


def main_rag():
    main("rag")


def main_dataprep():
    main("dataprep")


def main_modelbuilder():
    main("modelbuilder")


def main_serve():
    main("serve")


if __name__ == "__main__":
    main()
