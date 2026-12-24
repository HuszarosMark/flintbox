"""The local pages of Flintbox Serve (127.0.0.1, with the access token): settings, keys, usage. Not reachable from the network."""
from __future__ import annotations

import asyncio
import os

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import Response

from . import serve, share


def _only_here():
    if not serve.on():
        raise HTTPException(404)


router = APIRouter(prefix="/api/serve", dependencies=[Depends(_only_here)])


def _try(fn, *a):
    try:
        return fn(*a)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    except KeyError:
        raise HTTPException(404, "This key does not exist any more") from None


@router.get("")
async def info():
    return await serve.status()


@router.put("")
async def change(body: dict = Body(...)):
    if "autostart" in body:
        serve.autostart(bool(body["autostart"]))
    _try(serve.update, body)
    await share.apply()
    return await serve.status()


@router.get("/models")
async def models():
    """What clients see, and every model a name can stand for."""
    return {"offered": [{"id": n, **v} for n, v in (await serve.offered()).items()],
            "all": [{"id": n, "owner": r["owner"], "ctx": r["ctx"]} for n, r in (await share.routes()).items()]}


@router.post("/keys")
async def add_key(body: dict = Body(...)):
    k, key = _try(serve.new_key, body)
    return {**k, "key": key}


@router.patch("/keys/{kid}")
async def edit_key(kid: str, body: dict = Body(...)):
    return _try(serve.change_key, kid, body)


@router.post("/keys/{kid}/replace")
async def renew_key(kid: str):
    k, key = _try(serve.replace_key, kid)
    return {**k, "key": key}


@router.delete("/keys/{kid}")
async def remove_key(kid: str):
    _try(serve.delete_key, kid)
    return {"ok": True}


@router.get("/usage")
async def usage(days: int = 7):
    return serve.usage(days)


@router.get("/usage.csv")
async def usage_file(days: int = 30):
    return Response("\ufeff" + serve.usage_csv(days), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="flintbox-usage.csv"'})


@router.post("/certificate")
async def certificate():
    """A new certificate, for example after the computer got another address. Clients have to trust it again."""
    await asyncio.to_thread(serve.make_cert)
    await share.apply()
    return await serve.status()


@router.get("/certificate")
async def certificate_file():
    files = serve.cert_files()
    if not files:
        raise HTTPException(404)
    with open(files[0], "rb") as fh:
        pem = fh.read()
    return Response(pem, media_type="application/x-pem-file", headers={"Content-Disposition": 'attachment; filename="flintbox-serve.crt"'})


QUIT = None  # the background server's own way to end (desktop.py)


@router.post("/quit")
async def quit_server():
    if QUIT:
        asyncio.get_running_loop().call_later(0.3, QUIT)
        return {"ok": True, "pid": os.getpid()}
    raise HTTPException(409, "This server was started from a command line; stop it there.")
