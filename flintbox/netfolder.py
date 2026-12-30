"""Folders of a NAS or another computer: what the user types becomes a path, and what Windows answers becomes a sentence.

A computer that is switched off is only given up by Windows after up to 45 seconds. So such questions are asked in a thread of
their own that nobody has to wait for, neither the page nor the end of the program."""
from __future__ import annotations

import asyncio
import os
import re
import stat
import threading
from concurrent.futures import Future
from pathlib import Path
from urllib.parse import unquote

WAIT = 15  # s: a NAS whose disks were asleep needs up to 10
EXAMPLE = r"\\NAS\documents"
OFF = {51, 53, 54, 55, 59, 64, 121, 1203, 1222, 1225, 1231, 1232, 1236}
SIGN_IN = {86, 1326, 1327, 1330, 1331, 1907, 1909, 2202}


def ask(fn, *args) -> Future:
    """fn(*args) in a thread that does not hold up the end of the program."""
    f: Future = Future()
    f.set_running_or_notify_cancel()  # whoever stops waiting does not cancel it: the answer comes later and is dropped

    def work():
        try:
            f.set_result(fn(*args))
        except BaseException as e:  # noqa: BLE001 - it belongs to whoever asked
            f.set_exception(e)
    threading.Thread(target=work, daemon=True, name="network folder").start()
    return f


def exists(path) -> bool:
    """Is it there, and does it answer? Any error is a no: also a password that is not right any more."""
    try:
        os.stat(path)
        return True
    except (OSError, ValueError):
        return False


async def there(path, wait: float = 45) -> bool:
    try:
        return await asyncio.wait_for(asyncio.wrap_future(ask(exists, path)), wait)
    except asyncio.TimeoutError:
        return False


def clean(text: str) -> str:
    r"""The path in what was typed or pasted: \\nas\docs, //nas/docs, smb://nas/docs, "\\nas\docs", Z:\docs. ValueError: a hint."""
    t = str(text or "").strip().strip("\"'“”„").strip()
    if not t:
        raise ValueError(f"Enter the address of the folder, for example {EXAMPLE}")
    if re.match(r"(?i)https?:", t):
        raise ValueError("This is the address of a website. Add it as a website, or enter the folder as " + EXAMPLE)
    if m := re.match(r"(?i)(?:smb|cifs|file):(?=//)", t):
        t = unquote(t[m.end():])
        if re.match(r"///[A-Za-z]:", t):
            t = t[3:]
    t = t.replace("/", "\\")
    if re.match(r"\\\\[^\\]*@", t):  # \\host@SSL\ is a web server; smb://user:password@host
        raise ValueError(r"Leave out the user name and the password: \\NAS\folder. Windows asks for them when you open the folder in the Explorer.")
    if re.search(r'[<>"|?*\x00-\x1f]', t[4:] if t.startswith(("\\\\?\\", "\\\\.\\")) else t):
        raise ValueError('These characters are not allowed in the name of a folder: < > " | ? *')
    if re.fullmatch(r"[A-Za-z]:", t):
        return t + "\\"
    if re.match(r"[A-Za-z]:\\", t):
        return os.path.normpath(t)
    if not t.startswith("\\\\") or t.startswith(("\\\\?\\", "\\\\.\\")):
        raise ValueError(f"A folder in the network begins with two backslashes and the name of the computer: {EXAMPLE}")
    parts: list[str] = []
    for i, p in enumerate(x for x in t.split("\\") if x and x != "."):
        if p == "..":
            if i < 2 or len(parts) < 3:
                raise ValueError(f"Enter the computer and the shared folder: {EXAMPLE}")
            parts.pop()
        else:
            parts.append(p)
    if len(parts) < 2:
        raise ValueError(f"Add the name of the shared folder after the computer: \\\\{parts[0] if parts else 'NAS'}\\documents")
    return "\\\\" + "\\".join(parts)


def reason(e: OSError, path: str) -> str:
    """Why the folder cannot be used, and what to do."""
    net = path.startswith("\\\\")
    host, share = (path[2:].split("\\") + [""])[:2] if net else (path[:2], "")
    code = getattr(e, "winerror", None) or 0
    here = f"Open {path} in the Windows Explorer"
    if code in OFF:
        return f"{host} does not answer. Is it switched on and in the same network, and is the name right? Its IP address works too, as in \\\\192.168.0.20\\{share or 'documents'}."
    if code == 67:
        return f"{host} has no shared folder called “{share}”. Open \\\\{host} in the Windows Explorer to see its folders."
    if code in SIGN_IN:
        return f"{host} does not accept the sign-in. {here}, enter the user name and the password, tick “Remember my credentials”, and try again."
    if code == 1219:
        return f"Windows is already connected to {host} with another user name. Disconnect that connection in the Explorer, or sign out of Windows once, and try again."
    if code == 1272:
        return f"Windows does not open folders of {host} as a guest. Set up a user on the NAS, sign in with it in the Explorer, and try again."
    if code in (384, 1240):
        return f"{host} only offers the outdated and unsafe SMB 1. Switch on SMB 2 or 3 in the settings of the NAS."
    if isinstance(e, PermissionError):
        return f"Your user may not read {path}. {here} and sign in there, or give your user the right to read it."
    if isinstance(e, (FileNotFoundError, NotADirectoryError)):
        return f"{path} does not exist." + ("" if net else " A network drive has to be connected in the Explorer first.")
    return f"{path} cannot be opened: {e}"


def _look(path: str) -> str:
    from .rag import _refused
    if stat.S_ISDIR(os.stat(path).st_mode):
        with os.scandir(path) as it:
            next(it, None)
        return ""
    return _refused(Path(path))


async def check(path: str):
    """Can its files be read now? ValueError says why not."""
    try:
        why = await asyncio.wait_for(asyncio.wrap_future(ask(_look, path)), WAIT)
    except asyncio.TimeoutError:
        raise ValueError(reason(OSError(0, "", path, 53), path)) from None
    except OSError as e:
        raise ValueError(reason(e, path)) from None
    if why:
        raise ValueError(f"{path} cannot be read: {why}")
