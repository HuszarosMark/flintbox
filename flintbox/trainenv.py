"""Where training runs: the Windows training environment (~/.flintbox/train-env) or one inside WSL 2 (Linux).

Training in WSL is usually faster and lighter on memory for the same GPU: PyTorch's own Triton, the Liger kernels (fused
RMSNorm / SwiGLU / cross-entropy), flash-linear-attention and bitsandbytes are first-class on Linux, and Windows' shared
GPU memory fallback (which silently makes an overflowing run 5-10x slower) does not apply. The GPU is shared with Windows
through the NVIDIA driver; nothing else is needed on the Windows side.

  backend "windows"  python.exe in ~/.flintbox/train-env (as before)
  backend "wsl"      <distro>: ~/.flintbox/train-env/bin/python, started with wsl.exe; Windows paths in the job's config
                     become /mnt/<drive>/... paths, environment variables cross over with WSLENV

Training (Model Builder: adapt and build) and the GGUF export use the chosen backend. The model inspector and the test
bench stay on Windows (they run on the CPU or are short).
"""
from __future__ import annotations

import json
import re
import shlex
import shutil
import subprocess

from .config import IS_WIN, load

WSL_ENV = ".flintbox/train-env"  # relative to the Linux home
DISTRO_NAME, DISTRO_IMAGE = "FlintboxTrain", "Ubuntu-24.04"  # Flintbox's own distribution: nothing else is touched
# Triton (Liger kernels, flash-linear-attention) compiles a small C helper on first use: it needs gcc and the Python
# headers. Flintbox's own distribution runs as root, so they are installed with apt; elsewhere without sudo, the
# training simply runs without those kernels (train_script checks for a compiler).
BUILD_TOOLS = ('if command -v gcc >/dev/null 2>&1 && [ -e /usr/include/python3.12/Python.h ]; then echo "C compiler: ok"; '
               'elif [ "$(id -u)" = 0 ]; then apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq '
               'gcc libc6-dev python3.12-dev >/dev/null && echo "C compiler: installed"; '
               'else echo "no C compiler and no root: the Triton kernels (Liger, flash-linear-attention) stay off"; fi')
WSL_PKGS_EXTRA = ["liger-kernel", "flash-linear-attention"]  # fast kernels that need Linux Triton
_NOWIN = {"creationflags": subprocess.CREATE_NO_WINDOW} if IS_WIN else {}
_home: dict[str, str] = {}


def settings(cfg: dict | None = None) -> dict:
    """The chosen backend. Not chosen yet: Windows, unless only Flintbox's own WSL distribution is there (a setup that
    installed just the WSL environment)."""
    t = ((cfg or load()).get("train") or {})
    b = t.get("backend")
    if b not in ("windows", "wsl"):
        from . import train
        b = "wsl" if not train.env_python().exists() and DISTRO_NAME in distros() else "windows"
    return {"backend": b, "distro": bare_name(str(t.get("wsl_distro") or ""))}


def bare_name(d: str) -> str:
    """The name wsl.exe knows. Up to 0.17.0 the page sent (and could save) the label "FlintboxTrain (Flintbox's own)"."""
    return DISTRO_NAME if d.startswith(DISTRO_NAME + " (") else d


def is_wsl(cfg: dict | None = None) -> bool:
    return settings(cfg)["backend"] == "wsl"


def to_wsl(p: str) -> str:
    """C:\\Users\\x -> /mnt/c/Users/x (other strings unchanged)."""
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", p or "")
    if not m:
        return p
    return f"/mnt/{m.group(1).lower()}/" + m.group(2).replace("\\", "/")


def on_network(p: str) -> bool:
    """Is this Windows path on another computer (\\\\nas\\share, or a drive letter that stands for one)? WSL does not see such folders."""
    p = str(p or "")
    if re.match(r"^[\\/]{2}(?![?.][\\/])", p) or re.match(r"^\\\\\?\\UNC\\", p, re.I):
        return True
    if not IS_WIN or not re.match(r"^[A-Za-z]:", p):
        return False
    import ctypes
    return ctypes.windll.kernel32.GetDriveTypeW(p[:2] + "\\") == 4  # DRIVE_REMOTE


def check_folders(*paths):
    """A run in WSL would take a network folder for a file name, and its result would end up somewhere else."""
    for p in paths:
        if p and on_network(p):
            raise RuntimeError(f"The training environment in WSL cannot use the network folder {p}. Choose a folder on this computer, or switch the "
                               "training environment to Windows (Settings of Model Builder).")


def to_backend(obj, wsl: bool):
    """Every Windows path inside a config (nested) as the backend sees it."""
    if not wsl:
        return obj
    if isinstance(obj, str):
        return to_wsl(obj)
    if isinstance(obj, list):
        return [to_backend(x, wsl) for x in obj]
    if isinstance(obj, dict):
        return {k: to_backend(v, wsl) for k, v in obj.items()}
    return obj


def _wsl_exe() -> str | None:
    return shutil.which("wsl.exe") or shutil.which("wsl") if IS_WIN else None


def _decode(b: bytes) -> str:
    """wsl.exe writes its own messages in UTF-16LE, the Linux programs it starts in UTF-8."""
    if len(b) > 1 and b[1:2] == b"\x00":
        return b.decode("utf-16-le", "replace")
    return b.decode("utf-8", "replace")


def distros() -> list[str]:
    exe = _wsl_exe()
    if not exe:
        return []
    try:
        r = subprocess.run([exe, "-l", "-q"], capture_output=True, timeout=20, **_NOWIN)
    except Exception:  # noqa: BLE001
        return []
    if r.returncode:
        return []
    names = [ln.strip().strip("\x00") for ln in _decode(r.stdout).splitlines()]
    return [n for n in names if n and not n.lower().startswith(("docker-desktop",))]


def distro(cfg: dict | None = None) -> str:
    d = settings(cfg)["distro"]
    if d:
        return d
    ds = distros()
    return DISTRO_NAME if DISTRO_NAME in ds else ds[0] if ds else ""


def default_location() -> str:
    """Where a new distribution goes: the fixed drive other than the system drive with the most free space (models and
    the environment are big), else next to Flintbox's data."""
    import os
    sysd = (os.environ.get("SystemDrive") or "C:").upper()
    best, free = "", 0
    if IS_WIN:
        for letter in "DEFGHIJKLMNOPQRSTUVWXYZ":
            root = f"{letter}:\\"
            if f"{letter}:" == sysd or not os.path.isdir(root):
                continue
            try:
                f = shutil.disk_usage(root).free
            except OSError:
                continue
            if f > free and f > 40 * 2**30:
                best, free = root, f
    if best:
        return best + "Flintbox\\WSL"
    from .config import DATA_DIR
    return str(DATA_DIR / "wsl")


def create_cmd(location: str) -> list[str]:
    """Install Flintbox's own Ubuntu (24.04 LTS) as a separate distribution at `location` (its disk file goes there)."""
    if not re.match(r"^[A-Za-z]:[\\/]", location or ""):
        raise RuntimeError("Choose a folder on a drive for the WSL distribution, e.g. D:\\Flintbox\\WSL")
    return [_wsl_exe() or "wsl.exe", "--install", DISTRO_IMAGE, "--name", DISTRO_NAME, "--location", location,
            "--no-launch", "--web-download"]


def wsl_home(d: str) -> str:
    if d not in _home:
        r = subprocess.run([_wsl_exe() or "wsl.exe", "-d", d, "--exec", "sh", "-c", "printf %s \"$HOME\""],
                           capture_output=True, timeout=120, **_NOWIN)
        h = _decode(r.stdout).strip()
        if r.returncode or not h.startswith("/"):
            raise RuntimeError(f"WSL distribution “{d}” does not start: {_decode(r.stderr).strip()[:300]}")
        _home[d] = h
    return _home[d]


def wsl_python(d: str) -> str:
    return f"{wsl_home(d)}/{WSL_ENV}/bin/python"


def wsl_prefix(d: str, pidfile: str = "") -> list[str]:
    """wsl.exe … that runs the following arguments as a program (and writes its process id, to stop it later)."""
    exe = _wsl_exe() or "wsl.exe"
    if pidfile:
        return [exe, "-d", d, "--exec", "sh", "-c", f'echo $$ > {shlex.quote(pidfile)}; exec "$@"', "sh"]
    return [exe, "-d", d, "--exec"]


def python_cmd(args: list[str], pidfile: str = "", cfg: dict | None = None) -> list[str]:
    """[python, *args] for the chosen backend; Windows paths among the args are translated."""
    from . import train
    if not is_wsl(cfg):
        return [str(train.env_python()), *args]
    d = distro(cfg)
    if not d:
        raise RuntimeError("Training in WSL is chosen, but no WSL distribution is installed")
    return [*wsl_prefix(d, pidfile), wsl_python(d), *[to_wsl(a) for a in args]]


def job_python(job):
    """py(*args): a command with the chosen backend's python for this job. In WSL it writes its process id and carries the job's
    name (`-X` takes any), so that Stop finds and ends the Linux process too."""
    if not is_wsl():
        return lambda *a: python_cmd([str(x) for x in a])
    job.cfg["wsl_pidfile"] = f"/tmp/flintbox-{job.id}.pid"
    job.save()
    return lambda *a: python_cmd(["-X", f"flintbox={job.id}", *(str(x) for x in a)], job.cfg["wsl_pidfile"])


def child_env(env: dict, cfg: dict | None = None) -> dict:
    """Variables that must reach the Linux process (wsl.exe passes only those named in WSLENV)."""
    if not is_wsl(cfg):
        return env
    keys = [k for k in ("HF_TOKEN", "PYTHONUNBUFFERED", "PYTHONIOENCODING", "USE_HUB_KERNELS", "HF_HUB_DISABLE_SYMLINKS_WARNING",
                        "CUDA_VISIBLE_DEVICES", "HF_HUB_OFFLINE") if k in env]
    have = [x for x in env.get("WSLENV", "").split(":") if x]
    return {**env, "WSLENV": ":".join(dict.fromkeys(have + [f"{k}/u" for k in keys]))}


def stop_pid(pidfile: str, cfg: dict | None = None) -> None:
    """End the Linux process of a run. Process ids are used again after a restart of Linux, so it must still be this run's:
    its command line names the run's folder."""
    d = distro(cfg)
    if d and pidfile:
        f, run = shlex.quote(pidfile), shlex.quote(pidfile.rsplit("/", 1)[-1].removeprefix("flintbox-").removesuffix(".pid"))
        mine = f"grep -qaF -- {run} /proc/$p/cmdline 2>/dev/null"
        subprocess.run([*wsl_prefix(d), "sh", "-c", f'p=$(cat {f} 2>/dev/null) || exit 0; if {mine}; then kill -TERM $p; '
                        f"for i in 1 2 3 4; do sleep 0.5; {mine} || break; done; {mine} && kill -KILL $p; fi; rm -f {f}"],
                       capture_output=True, timeout=60, **_NOWIN)


def install_cmds(variant: str, d: str, builder: bool = True, location: str = "") -> list[list[str]]:
    """Set up the training environment inside WSL: uv (in the Linux home), Python 3.12, PyTorch and the libraries.
    For Flintbox's own distribution that does not exist yet, it is created first (at `location`)."""
    from . import train
    first = []
    if d == DISTRO_NAME and DISTRO_NAME not in distros():
        first = [create_cmd(location or default_location())]
    pre = wsl_prefix(d)
    env, uv = f"$HOME/{WSL_ENV}", "$HOME/.local/bin/uv"
    pk = train.PKGS + (["bitsandbytes>=0.45"] if variant == "cuda" else []) + (WSL_PKGS_EXTRA if variant == "cuda" else [])
    if builder and variant != "cuda":
        pk = pk + ["flash-linear-attention"]

    def sh(script: str) -> list[str]:
        return [*pre, "sh", "-c", script]
    return first + [
        sh(BUILD_TOOLS),
        sh("command -v curl >/dev/null 2>&1 && curl -LsSf https://astral.sh/uv/install.sh | sh "
           "|| wget -qO- https://astral.sh/uv/install.sh | sh"),
        sh(f"{uv} venv --allow-existing {env} --python {train.install_spec()['python']}"),
        sh(f"{uv} pip install --python {env}/bin/python torch --index-url {train.TORCH_INDEX[variant]}"),
        sh(f"{uv} pip install --python {env}/bin/python " + " ".join(shlex.quote(p) for p in pk)),
    ]


CHECK = ("import json,importlib.util as u;r={};\ntry:\n import torch;r['torch']=torch.__version__;"
         "r['cuda']=torch.cuda.is_available();r['gpu']=torch.cuda.get_device_name(0) if r['cuda'] else ''\n"
         "except Exception as e: r['error']=str(e)\n"
         "for m in ['transformers','peft','bitsandbytes','datasets','liger_kernel','fla']: r[m]=bool(u.find_spec(m))\n"
         "print(json.dumps(r))")


def wsl_status(d: str = "", deep: bool = True) -> dict:
    """WSL: available?, distributions, the chosen one, and whether its training environment works (deep: start it)."""
    exe = _wsl_exe()
    st = {"available": bool(exe), "distros": distros() if exe else [], "distro": d or "", "own": DISTRO_NAME,
          "location": default_location() if exe else ""}
    if not st["distros"]:
        return st
    st["distro"] = d if d in st["distros"] else DISTRO_NAME if DISTRO_NAME in st["distros"] else st["distros"][0]
    if not deep:
        return st
    try:
        py = wsl_python(st["distro"])
    except Exception as e:  # noqa: BLE001
        return {**st, "error": str(e)}
    r = subprocess.run([*wsl_prefix(st["distro"]), "sh", "-c", f'test -x {shlex.quote(py)} && {shlex.quote(py)} -c {shlex.quote(CHECK)}'],
                       capture_output=True, timeout=180, **_NOWIN)
    st["installed"] = r.returncode == 0 or bool(_decode(r.stdout).strip())
    try:
        st.update(json.loads(_decode(r.stdout).strip().splitlines()[-1]))
    except Exception:  # noqa: BLE001
        st["installed"] = False
    st["path"] = f"{st['distro']}: ~/{WSL_ENV}"
    return st


def save(backend: str, d: str = "") -> dict:
    from .config import load as _load, save as _save
    if backend not in ("windows", "wsl"):
        raise RuntimeError("Unknown training backend")
    if backend == "wsl" and not (d or distros()):
        raise RuntimeError("No WSL distribution yet – set up the WSL training environment first")
    d = bare_name(d)
    cfg = _load()
    cfg["train"] = {**(cfg.get("train") or {}), "backend": backend, "wsl_distro": d}
    _save(cfg)
    return settings(cfg)


def pip_cmd(pkgs: list[str], cfg: dict | None = None) -> list[str] | None:
    """Install a few small packages into the chosen environment (None: no uv)."""
    from . import train
    if is_wsl(cfg):
        d = distro(cfg)
        return [*wsl_prefix(d), "sh", "-c", f"$HOME/.local/bin/uv pip install --quiet --python $HOME/{WSL_ENV}/bin/python "
                + " ".join(shlex.quote(x) for x in pkgs)]
    uv = shutil.which("uv")
    return [uv, "pip", "install", "--quiet", "--python", str(train.env_python()), *pkgs] if uv else None


def ready(cfg: dict | None = None) -> bool:
    """Is there an environment to train in (without starting WSL: the Windows one, or WSL chosen with a distribution)?"""
    from . import train
    return bool(distro(cfg)) if is_wsl(cfg) else train.env_python().exists()
