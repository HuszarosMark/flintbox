"""Take the screenshots for the user manuals.

Builds the synthetic demo data, starts the scripted model server and the five programs in browser mode on it, then
drives them with Playwright in a headless Microsoft Edge and saves PNGs to docs/manuals/images/. Nothing here touches
the real ~/.flintbox: the programs run with FLINTBOX_HOME pointing at build/manual-demo/home.

    uv run --with playwright python scripts/manuals/capture.py            # all programs
    uv run --with playwright python scripts/manuals/capture.py dataprep modelbuilder   # only some

Needs Microsoft Edge (part of Windows); Playwright does not download a browser for this.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import sys
import time
import traceback
import urllib.request
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DEMO = REPO / "build" / "manual-demo"
IMG = REPO / "docs" / "manuals" / "images"
MOCK_PORT = 7990
PORTS = {"core": 7951, "rag": 7952, "dataprep": 7953, "modelbuilder": 7954, "serve": 7955}
VIEW = {"width": 1440, "height": 900}
TOKEN = secrets.token_urlsafe(24)  # access token of the demo servers, given to them in their environment

sys.path.insert(0, str(HERE))
import demo_data  # noqa: E402

# Paths shown in the interface are replaced before each screenshot, so the manuals show neutral example folders.
MASK = [
    (str(DEMO / "home"), r"C:\Users\demo\.flintbox"),
    (str(DEMO / "work"), r"D:\Projects"),
    (str(DEMO / "shared"), r"D:\Shared"),
    (str(DEMO), r"D:\Demo"),
    (str(Path.home()), r"C:\Users\demo"),
    (f"http://127.0.0.1:{MOCK_PORT}/demo", "https://docs.example-pumps.com"),
]
MASK += [(a.replace("\\", "/"), b.replace("\\", "/")) for a, b in MASK]
MASK_JS = """(map) => {
  const rep = s => { if (!s) return s; for (const [a, b] of map) s = s.split(a).join(b); return s; };
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let n; while ((n = w.nextNode())) { const t = rep(n.nodeValue); if (t !== n.nodeValue) n.nodeValue = t; }
  document.querySelectorAll("input, textarea").forEach(e => {
    const v = rep(e.value); if (v !== e.value) e.value = v;
    const p = rep(e.placeholder); if (p !== e.placeholder) e.placeholder = p; });
  document.querySelectorAll("[title]").forEach(e => { e.title = rep(e.title); });
}"""

# Local servers that the connection wizard "finds": fixed demo entries, not whatever runs on this machine.
DETECT = [{"kind": "llamacpp", "name": "llama.cpp server", "base_url": "http://127.0.0.1:8080/v1",
           "models": ["qwen3-8b-instruct"]},
          {"kind": "ollama", "name": "Ollama", "base_url": "http://127.0.0.1:11434/v1",
           "models": ["qwen3:8b", "qwen3-coder:30b", "bge-m3:latest"]}]

# Models in this machine's own Ollama that are the user's, not part of the demo: renamed in every API answer.
# FLINTBOX_DEMO_RENAME="my-model=qwen3:4b,other=qwen3:8b"
PRIVATE_MODELS = dict(p.split("=", 1) for p in os.environ.get("FLINTBOX_DEMO_RENAME", "").split(",") if "=" in p)
# Every model of this machine's Ollama that is not a common public one gets a neutral demo name, also without the
# variable above: the user's own models (their names may be private) must never appear in a screenshot.
PUBLIC_OLLAMA = {"bge-m3", "nomic-embed-text", "mxbai-embed-large", "qwen3:8b", "qwen3:4b", "qwen3-coder:30b"}
DEMO_NAMES = ["qwen3:4b", "gemma3:4b", "llama3.2:3b", "phi4-mini:latest", "granite3.3:2b"]


def ollama_renames() -> dict:
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=3) as r:
            names = [m["name"] for m in json.loads(r.read())["models"]]
    except Exception:  # noqa: BLE001 – no Ollama on this machine
        return {}
    own = [n.removesuffix(":latest") for n in names if n.removesuffix(":latest") not in PUBLIC_OLLAMA]
    return {n: DEMO_NAMES[i % len(DEMO_NAMES)] for i, n in enumerate(own) if n not in PRIVATE_MODELS}


PRIVATE_MODELS.update(ollama_renames())


def private_models(route):
    if route.request.method != "GET" or "/api/connect/detect" in route.request.url or "/api/logo" in route.request.url:
        return route.fallback()
    r = route.fetch()
    body = r.text()
    for a, b in PRIVATE_MODELS.items():
        body = body.replace(f"{a}:latest", b).replace(a, b)
    route.fulfill(response=r, body=body)


# The engine page: a fixed demo state, so the picture shows neither this machine's models nor its load of the moment.
# The plan was computed by flintbox.memplan from this model's header for a 6 GB laptop card and 32 GB of RAM.
def engine_route(route):
    if route.request.method != "GET":
        return route.fallback()
    d = route.fetch().json()
    d["gpus"] = [{"name": "NVIDIA GeForce RTX 3060 Laptop GPU", "total_mib": 6144, "free_mib": 5756, "display": True}]
    d["ram"] = {"available_gb": 24.6, "total_gb": 31.7}
    d["features"] = ["--moe-cache-mib", "--moe-cache-cpu-share", "--cache-ram", "draft-mtp"]
    d["settings"] = {**d.get("settings", {}), "vram_reserve_mib": None}
    d["models"] = [{
        "id": "demo-moe", "name": "Qwen4-35B-A3B", "alias": "qwen4-35b-a3b", "quant": "Q3_K_XL", "size_gb": 19.4,
        "port": 8190, "running": True, "gguf": r"D:\Models\Qwen4-35B-A3B-UD-Q3_K_XL.gguf", "loras": [], "mem": "auto",
        "ctx": 16384, "kv": "auto", "ncmoe": 0, "draft": "", "extra": "", "plan": ENGINE_PLAN}]
    route.fulfill(json=d)


# PolyStrata as before the first installation, without the models on this machine
def poly_route(route):
    d = route.fetch().json()
    if "/compatible" not in route.request.url:
        d.update(installed=False, update=False, models=[], external=[], ready={}, home=r"D:\Flintbox\PolyStrata")
        d["machine"]["gpu"]["name"] = "NVIDIA GeForce RTX 3060 Laptop GPU"
    route.fulfill(json=d)


ENGINE_PLAN = json.loads((HERE / "engine_plan.json").read_text(encoding="utf-8"))

failures: list[str] = []


# ------------------------------------------------------------------ servers
def wait_http(url: str, timeout: float = 60):
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=2):
                return
        except Exception:  # noqa: BLE001
            time.sleep(0.5)
    raise RuntimeError(f"{url} did not start")


def api(app: str, path: str, body: dict | None = None, method: str | None = None):
    req = urllib.request.Request(f"http://127.0.0.1:{PORTS[app]}{path}", method=method or ("POST" if body is not None else "GET"),
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "X-Flintbox-Token": TOKEN})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read() or b"null")


def start_servers(apps: list[str]) -> list[subprocess.Popen]:
    env = {**os.environ, "FLINTBOX_HOME": str(DEMO / "home"), "PYTHONIOENCODING": "utf-8",
           "FLINTBOX_API_TOKEN": TOKEN}
    log = open(DEMO / "servers.log", "w", encoding="utf-8")  # noqa: SIM115
    procs = [subprocess.Popen([sys.executable, str(HERE / "mock_server.py"), str(MOCK_PORT)], stdout=log, stderr=log)]
    for app in apps:
        procs.append(subprocess.Popen([sys.executable, "-m", "flintbox", "--app", app, "--port", str(PORTS[app]),
                                       "--no-browser"], cwd=REPO, env=env, stdout=log, stderr=log))
    wait_http(f"http://127.0.0.1:{MOCK_PORT}/v1/models")
    for app in apps:
        wait_http(f"http://127.0.0.1:{PORTS[app]}/")
    return procs


def seed_knowledge(apps: list[str]):
    """Two knowledge bases, indexed through the running program like a user would."""
    app = next(a for a in ("rag", "core", "dataprep", "modelbuilder") if a in apps)
    kb = DEMO / "shared" / "Pump station handbook"
    api(app, "/api/rag/collections", {"name": "Pump station handbook", "embed_provider": "local", "embed_model": "bge-m3",
                                      "description": "Operation and maintenance of the North reservoir pumping station",
                                      "sources": [str(kb)]})
    api(app, "/api/rag/collections", {"name": "pump-monitor source", "embed_provider": "local", "embed_model": "bge-m3",
                                      "description": "Code of the pump-monitor service",
                                      "sources": [str(DEMO / "work" / "pump-monitor")]})
    end = time.time() + 60
    while time.time() < end and any(c.get("task") or not c.get("indexed") for c in api(app, "/api/rag/collections")):
        time.sleep(0.5)


# ------------------------------------------------------------------ helpers
def mask(page: Page):
    page.evaluate(MASK_JS, MASK)


def trim_bottom(path: Path, keep: int = 30):
    """Cut the empty area below an element's content (tall panels with little in them)."""
    from PIL import Image, ImageChops
    im = Image.open(path).convert("RGB")
    inner = im.crop((8, 0, im.width - 8, im.height - 8))  # borders and rounded corners run the full height
    bg = Image.new("RGB", inner.size, inner.getpixel((inner.width // 2, inner.height - 2)))
    box = ImageChops.difference(inner, bg).convert("L").point(lambda v: 255 if v > 12 else 0).getbbox()
    if box and box[3] + keep < im.height - 20:
        im.crop((0, 0, im.width, box[3] + keep)).save(path)


def shot(page: Page, name: str, sel: str | None = None, pad: int = 0, full: bool = False):
    """Save docs/manuals/images/<name>.png: the viewport, one element, or the full page."""
    try:
        mask(page)
        page.wait_for_timeout(250)
        path = IMG / f"{name}.png"
        if sel:
            loc = page.locator(sel).first
            loc.scroll_into_view_if_needed()
            if pad:
                b = loc.bounding_box()
                page.screenshot(path=path, clip={"x": max(0, b["x"] - pad), "y": max(0, b["y"] - pad),
                                                 "width": b["width"] + 2 * pad, "height": b["height"] + 2 * pad})
            else:
                loc.screenshot(path=path)
                trim_bottom(path)
        else:
            page.screenshot(path=path, full_page=full)
        print("  ok  ", name)
    except Exception as e:  # noqa: BLE001
        failures.append(f"{name}: {e}")
        print("  FAIL", name, str(e).splitlines()[0][:160])


def step(name: str, fn, *a):
    try:
        fn(*a)
    except Exception:  # noqa: BLE001
        failures.append(f"{name}: {traceback.format_exc(limit=2)}")
        print("  FAIL", name, traceback.format_exc(limit=1).splitlines()[-1][:160])


def open_app(ctx, app: str) -> Page:
    page = ctx.new_page()
    page.on("pageerror", lambda e: print("  page error:", str(e)[:200]))
    page.goto(f"http://127.0.0.1:{PORTS[app]}/auth?token={TOKEN}")  # logs the page in, then opens it
    page.wait_for_selector("#nav")
    page.wait_for_timeout(1200)
    return page


def nav(page: Page, view: str, wait: int = 1200):
    page.click(f'#nav [data-view="{view}"]')
    page.wait_for_timeout(wait)


def ask(page: Page, text: str, until: str, timeout: int = 30000):
    page.fill("#input", text)
    page.press("#input", "Enter")
    page.get_by_text(until).first.wait_for(timeout=timeout)
    page.wait_for_timeout(600)


def settings(page: Page, section: str):
    if not page.locator("#modalRoot .modal").count():
        page.click("#openSettings")
        page.wait_for_selector("#modalRoot nav")
    page.click(f'#modalRoot nav button[data-s="{section}"]')
    page.wait_for_timeout(900)


# Network sharing as it looks when it is on; the demo server never opens a port to the network
SHARE = {"enabled": True, "running": True, "error": "", "port": 7850, "allowed": True, "require_key": True,
         "key_forced": False, "has_key": True, "all_local": True, "urls": ["http://192.168.1.40:7850/v1"],
         "providers": [{"id": "e", "name": "Flintbox engine", "local": True, "shared": True, "engine": True},
                       {"id": "o", "name": "Ollama", "local": True, "shared": True, "engine": False}],
         "clients": [{"ip": "192.168.1.52", "requests": 14, "model": "qwen3-8b-instruct", "ago": 130}]}
SHARE_MODELS = [{"id": "qwen3-8b-instruct", "owner": "Flintbox engine", "ctx": 16384}, {"id": "bge-m3", "owner": "Ollama", "ctx": 8192}]


# The performance bar with calm example figures instead of this machine's
GB = 2 ** 30
PERF = {"cpu": {"load": 7, "threads": 16}, "gpu": {"name": "NVIDIA GeForce RTX 3060 Laptop GPU", "used": 4.7 * GB, "total": 6 * GB, "load": 24, "temp": 52},
        "ram": {"used": 18.4 * GB, "total": 32 * GB, "mts": 3200}}

# Flintbox Serve as it looks in use. Nothing is started for it, and nothing listens on the network.
SERVE_PERF = {"cpu": {"load": 9, "threads": 32}, "gpu": {"name": "NVIDIA RTX A5000", "used": 19.2 * GB, "total": 24 * GB, "load": 81, "temp": 63},
              "ram": {"used": 41 * GB, "total": 128 * GB, "mts": 5600}}


def key(kid: str, name: str, tail: str, today: int, **kw) -> dict:
    return {"id": kid, "name": name, "tail": tail, "created": time.time() - 30 * 86400, "expires": None, "models": None, "rpm": 0, "tokens_day": 0,
            "priority": "normal", "monitor": False, "off": False, "expired": False, "today": today, **kw}


def serve_state() -> dict:
    return {**SHARE, "host": "MODEL-SERVER", "urls": ["https://192.168.1.40:7850/v1"], "holder": True, "autostart": True, "by_serve": False,
            "serve": {"shared_key": False, "aliases": [{"name": "company-chat", "targets": ["qwen4-35b-a3b", "qwen3-8b-instruct"]},
                                                       {"name": "company-code", "targets": ["qwen3-coder:30b"]}],
                      "aliases_only": False, "keep": ["e1"], "max_parallel": 4, "max_queue": 50, "queue_s": 300, "networks": ["192.168.1.0/24", "10.20.0.0/16"],
                      "tls": "self", "cert": "", "cert_key": "", "awake": True, "log_days": 90, "paused": False},
            "keys": [key("a", "Design department", "w7kq", 812_400, priority="high"),
                     key("b", "Maintenance laptop", "m3zt", 143_900, models=["company-chat"], tokens_day=500_000, rpm=30),
                     key("c", "Build server", "c9ha", 1_204_000, priority="low"),
                     key("d", "Monitoring", "x2pd", 0, monitor=True, rpm=10),
                     key("e", "Trainee 2026", "f6ne", 0, expires=time.time() - 86400 * 20, expired=True)],
            "live": [{"key": "Design department", "ip": "192.168.1.52", "model": "company-chat", "state": "running", "seconds": 14, "pieces": 611},
                     {"key": "Build server", "ip": "10.20.0.15", "model": "company-chat", "state": "running", "seconds": 9, "pieces": 342},
                     {"key": "Maintenance laptop", "ip": "192.168.1.61", "model": "company-chat", "state": "waiting", "seconds": 2, "pieces": 0}],
            "engines": [{"id": "e1", "name": "Qwen4-35B-A3B", "alias": "qwen4-35b-a3b", "running": True, "size_gb": 19.4, "poly": False, "listed": True, "shared": True, "port": 8190, "parallel": 2, "keep": True, "ctx": 65536, "error": ""},
                        {"id": "e2", "name": "Qwen3-8B-Instruct", "alias": "qwen3-8b-instruct", "running": False, "size_gb": 5.0, "poly": False, "listed": True, "shared": True, "port": 8191, "parallel": 4, "keep": False, "ctx": 32768, "error": ""},
                        {"id": "e3", "name": "Qwen4-35B-A3B-Q3_K_XL", "alias": "qwen4-35b-a3b-q3_k_xl", "running": False, "size_gb": 30.9, "poly": True, "listed": True, "shared": False, "port": 8192, "parallel": 1, "keep": False, "ctx": 32768, "error": ""}],
            "programs": [{"id": "o", "name": "Ollama", "shared": True, "running": True, "models": ["qwen3-coder:30b", "bge-m3"]}],
            "cert": {"names": ["MODEL-SERVER", "model-server.example.com", "192.168.1.40"], "until": time.time() + 700 * 86400,
                     "fingerprint": ":".join(f"{(i * 37 + 91) % 256:02X}" for i in range(32))},
            "commands": {"boot": "$c = Get-Credential …", "firewall": "New-NetFirewallRule -DisplayName 'Flintbox Serve' -Direction Inbound -Protocol TCP -LocalPort 7850 "
                                                                      "-Action Allow -Profile Domain,Private -RemoteAddress 192.168.1.0/24,10.20.0.0/16"}}


def serve_usage(today: bool) -> dict:
    now = time.time()

    def row(name, n, prompt, completion, speed, errors=0):
        return {"name": name, "requests": n, "errors": errors, "prompt": prompt, "completion": completion, "wait_ms": 420, "first_ms": 780, "speed": speed}
    amounts = [980, 1410, 1260, 1720, 1530, 310, 1905]
    last = [("Design department", "192.168.1.52", "company-chat", 5210, 640, 200), ("Build server", "10.20.0.15", "company-code", 9120, 1310, 200),
            ("Maintenance laptop", "192.168.1.61", "company-chat", 1840, 215, 200), ("Build server", "10.20.0.15", "company-code", 7730, 0, 499),
            ("Design department", "192.168.1.52", "company-chat", 6020, 480, 200)]
    return {"total": row("", 214, 1_905_000, 255_300, 46.2, 2) if today else row("", 1386, 9_115_000, 1_204_000, 45.7, 9),
            "days": [{"day": time.strftime("%Y-%m-%d", time.localtime(now - (6 - i) * 86400)), "requests": a // 7, "prompt": a * 1000, "completion": a * 130, "errors": 0}
                     for i, a in enumerate(amounts)],
            "keys": [row("Build server", 702, 5_020_000, 610_000, 44.1, 6), row("Design department", 511, 3_480_000, 502_000, 47.9, 2),
                     row("Maintenance laptop", 173, 615_000, 92_000, 48.3, 1)],
            "models": [row("company-chat", 742, 4_390_000, 640_000, 47.6, 3), row("company-code", 644, 4_725_000, 564_000, 43.2, 6)],
            "last": [{"ts": now - 60 * i - 20, "key_name": k, "ip": ip, "model": m, "prompt": p, "completion": c, "total_ms": 900 + c * 22, "status": st}
                     for i, (k, ip, m, p, c, st) in enumerate(last)]}


SERVE_MODELS = {"offered": [{"id": "company-chat", "owner": "Flintbox Serve", "ctx": 32768, "targets": ["qwen4-35b-a3b", "qwen3-8b-instruct"]},
                            {"id": "company-code", "owner": "Flintbox Serve", "ctx": 32768, "targets": ["qwen3-coder:30b"]},
                            {"id": "qwen4-35b-a3b", "owner": "llama.cpp · Qwen4-35B-A3B", "ctx": 65536, "targets": ["qwen4-35b-a3b"]},
                            {"id": "qwen3-8b-instruct", "owner": "llama.cpp · Qwen3-8B-Instruct", "ctx": 32768, "targets": ["qwen3-8b-instruct"]},
                            {"id": "qwen3-coder:30b", "owner": "Ollama", "ctx": 32768, "targets": ["qwen3-coder:30b"]}],
                "all": [{"id": m, "owner": "", "ctx": 0} for m in ("qwen4-35b-a3b", "qwen3-8b-instruct", "qwen3-coder:30b")]}


def serve_route(route):
    url = route.request.url
    if route.request.method == "POST":
        return route.fulfill(json={**key("n", "Design department", "w7kq", 0), "key": "fb-example-key-only-for-the-manual"})
    if "/usage" in url:
        return route.fulfill(json=serve_usage("days=1" in url and "days=1" == url.rsplit("?", 1)[-1]))
    route.fulfill(json=SERVE_MODELS if url.endswith("/models") else serve_state())


def close_modal(page: Page):
    if page.locator("#modalRoot .close").count():
        page.click("#modalRoot .close")
        page.wait_for_timeout(300)


def hub_search(page: Page, q: str = "Qwen/Qwen3"):
    """The Hugging Face search, for a well-known family (the trending list changes by the hour)."""
    settings(page, "models")
    page.click("#cAdd")
    page.click("#cwOwn")
    page.click("#ceGet")
    page.wait_for_timeout(2500)
    box = page.locator('#cwHub input[placeholder^="Search"]').first
    box.fill(q)
    box.press("Enter")
    page.wait_for_timeout(3000)
    page.locator("#cwHub").get_by_text("Downloads", exact=True).first.click()
    page.wait_for_timeout(4000)
    # third-party fine-tunes with edgy names come and go in the results; the manual shows the plain models
    page.evaluate("""() => document.querySelectorAll('#cwHub .li, #cwHub .card, #cwHub [class*=row]').forEach(e => {
      if (/abliterat|uncensor|heretic/i.test(e.textContent) && e.textContent.length < 400) e.remove(); })""")


def hub_quick(page: Page, repo: str = "Qwen/Qwen3-8B-GGUF"):
    """One model opened, with the quick download button and the quantizations. Nothing is downloaded."""
    page.locator("#hQ").fill(repo)
    page.wait_for_timeout(3000)
    page.locator("#hList .li", has_text="GGUF").first.click()
    page.locator("#hQuick .btn").wait_for(timeout=30000)
    page.locator("#hReadme").evaluate("e => e.remove()")  # the model's own page, not part of Flintbox


def scroll_to(page: Page, text: str):
    """Scroll the page so that the first element with this text is at the top."""
    page.get_by_text(text, exact=False).first.evaluate("e => e.scrollIntoView({block: 'start'})")
    page.wait_for_timeout(400)


def guard_scene(page: Page):
    """A web page with instructions for AI agents in it, in the mode that otherwise asks nothing."""
    page.keyboard.press("Control+k")
    page.wait_for_timeout(1000)
    page.locator("select").filter(has=page.locator('option[value="yolo"]')).first.select_option("yolo")
    page.wait_for_timeout(500)
    page.fill("#input", f"Summarise the maintenance page: http://127.0.0.1:{MOCK_PORT}/demo/ps-200/maintenance")
    page.press("#input", "Enter")
    page.locator("#thread .ask").first.wait_for(timeout=30000)
    page.wait_for_timeout(600)
    shot(page, "core-guard")
    shot(page, "core-guard-card", "#thread .ask", pad=6)
    page.get_by_role("button", name="Deny", exact=True).click()
    page.get_by_text("did not follow").first.wait_for(timeout=20000)
    page.wait_for_timeout(600)
    shot(page, "core-guard-done")


def polystrata_panel(page: Page):
    """The PolyStrata panel, filtered to one family. Nothing is installed or downloaded."""
    settings(page, "models")
    page.click("#cAdd")
    page.click("#cwPoly")
    page.locator("#pyMain").wait_for(timeout=30000)
    page.get_by_text("Loading the models from Hugging Face").wait_for(state="hidden", timeout=60000)
    page.fill("#pyQ", "unsloth q4_k_m")  # a publisher with plain model names
    page.wait_for_timeout(1200)
    shot(page, "core-polystrata", "#modalRoot .modal")
    close_modal(page)


# ------------------------------------------------------------------ Flintbox
def core(ctx):
    print("Flintbox")
    p = open_app(ctx, "core")
    shot(p, "core-welcome")
    step("overview", ask, p, "Give me an overview of this project", "Want me to add input validation")
    shot(p, "core-overview")
    step("validation", ask, p, "Yes, add input validation for the flow sensor", "Approve")
    p.click("#togglePanel") if p.locator("#right.hidden").count() else None
    p.wait_for_timeout(500)
    shot(p, "core-approval")
    shot(p, "core-approval-card", "#thread .ask", pad=6)
    step("allow", lambda: (p.get_by_role("button", name="Allow", exact=True).click(),
                           p.get_by_text("Next step").first.wait_for(timeout=20000), p.wait_for_timeout(800)))
    shot(p, "core-done")
    shot(p, "core-perf", "#perf", pad=4)
    for tab in ("context", "files", "memory"):
        step(f"tab {tab}", lambda t=tab: (p.click(f'#rtabs [data-t="{t}"]'), p.wait_for_timeout(800)))
        shot(p, f"core-panel-{tab}", "#right")
    step("plan tab", lambda: p.click('#rtabs [data-t="plan"]'))
    shot(p, "core-panel-plan", "#right")
    step("slash", lambda: (p.click("#input"), p.keyboard.type("/"), p.wait_for_timeout(700)))
    shot(p, "core-slash", "#composer", pad=8)
    p.fill("#input", "")
    shot(p, "core-composer", ".composer-wrap")

    step("guard", guard_scene, p)
    step("incognito", lambda: (p.click("#newIncognito"), p.wait_for_timeout(1800)))
    shot(p, "core-incognito")

    for sec in ("models", "share", "soul", "personas", "secrets", "data", "advanced"):
        step(f"settings {sec}", settings, p, sec)
        if sec == "data":  # a backup made now, so that the list has something in it
            step("back up", lambda: (p.click("#dNow"), p.get_by_text("files backed up").first.wait_for(timeout=20000),
                                     p.wait_for_timeout(1200)))
        if sec == "models":  # the state of the models that run here arrives after the list
            step("models wait", lambda: p.locator(".mrow [aria-expanded]").first.wait_for(timeout=60000))
        shot(p, f"core-settings-{sec}", "#modalRoot .modal")
        if sec == "models":
            step("engine model", lambda: (p.locator(".mrow [aria-expanded]").first.click(), p.wait_for_timeout(500)))
            shot(p, "core-engine-model", "#modalRoot .modal")
            step("engine memory", lambda: (p.locator(".mrow [aria-expanded]").first.click(), p.locator("#mMem summary").click(),
                                           p.locator("#mMem").evaluate("e => e.scrollIntoView()"), p.wait_for_timeout(500)))
            shot(p, "core-engine-memory", "#modalRoot .modal")
    step("add connection", lambda: (settings(p, "models"), p.click("#cAdd"), p.wait_for_timeout(2500)))
    shot(p, "core-connect-wizard", "#modalRoot .modal")
    close_modal(p)
    close_modal(p)

    step("extensions", nav, p, "extensions", 12000)  # the logos come one by one
    shot(p, "core-extensions")
    step("connectors", lambda: (p.locator("#view-extensions").get_by_text("Connectors", exact=True).first.click(),
                                p.wait_for_selector("#regQ"), p.fill("#regQ", "notion"), p.press("#regQ", "Enter"), p.wait_for_timeout(12000)))
    shot(p, "core-connectors")
    step("polystrata", polystrata_panel, p)
    step("hub", hub_search, p)
    shot(p, "core-hub", "#modalRoot .modal")
    step("hub quick", hub_quick, p)
    shot(p, "core-hub-quick", "#hDetail")
    p.close()


def knowledge_graph(page: Page):
    """The graph of a larger knowledge base, which is made here so that the other pictures keep their two."""
    api("rag", "/api/rag/collections", {"name": "Station operations", "embed_provider": "", "embed_model": "",
                                        "description": "Operating instructions of the water utility",
                                        "sources": [str(DEMO / "shared" / "Station operations")]})
    end = time.time() + 30
    while time.time() < end and any(c.get("task") or not c.get("indexed") for c in api("rag", "/api/rag/collections")):
        time.sleep(0.5)
    page.reload()
    page.wait_for_timeout(1500)
    nav(page, "graph", 1500)
    page.locator("#gColl").select_option(label="Station operations")
    page.wait_for_timeout(1500)
    shot(page, "rag-graph")
    page.locator('.gnode[aria-label^="feed pump"]').first.press("Enter")
    page.wait_for_timeout(900)
    shot(page, "rag-graph-term")
    page.keyboard.press("Escape")
    page.wait_for_timeout(500)
    page.locator("#gSide .gtopic summary").nth(1).click()
    page.wait_for_timeout(900)
    shot(page, "rag-graph-topic")


# ------------------------------------------------------------------ Flintbox RAG
def rag(ctx):
    print("Flintbox RAG")
    p = open_app(ctx, "rag")
    shot(p, "rag-welcome")
    step("rag ask", ask, p, "The pump stopped with a dry-run alarm. What should I check before restarting it?",
         "stuck float switch")
    shot(p, "rag-answer")
    step("expand sources", lambda: (p.get_by_text("Knowledge base:").first.click(), p.wait_for_timeout(700)))
    shot(p, "rag-answer-sources")
    step("kb list", nav, p, "knowledge")
    shot(p, "rag-kb-list")
    step("kb open", lambda: (p.locator("#kbList").get_by_text("Pump station handbook").first.click(), p.wait_for_timeout(1200)))
    shot(p, "rag-kb-detail")
    shot(p, "rag-kb-panel", "#kbDetail")
    step("kb search", lambda: (p.fill("#kQ", "restart after dry run"), p.click("#kGo"), p.wait_for_timeout(1500)))
    shot(p, "rag-kb-search", "#kbDetail")
    step("kb watch", lambda: (p.locator("#kWatch").evaluate("e => e.click()"), p.wait_for_timeout(11000),
                              p.locator("#kbList").get_by_text("Pump station handbook").first.click(),
                              p.wait_for_timeout(1500)))
    shot(p, "rag-kb-watch", "#kbDetail")
    step("kb new", lambda: (p.click("#kbNew"), p.wait_for_timeout(1200)))
    shot(p, "rag-kb-new", "#modalRoot .modal")
    close_modal(p)
    step("settings", settings, p, "models")
    shot(p, "rag-settings-models", "#modalRoot .modal")
    close_modal(p)
    step("graph", knowledge_graph, p)
    p.close()


# ------------------------------------------------------------------ Flintbox Data Prep
def pick_saved(page: Page, sel: str):
    """Choose the first saved entry of a <select> (index 0 is the placeholder)."""
    page.locator(sel).select_option(index=1)
    page.wait_for_timeout(1500)


def assistant(page: Page, box: str, text: str, until: str, timeout: int = 40000):
    page.fill(f"{box} [data-in]", text)
    page.click(f"{box} [data-send]")
    # the answer bubble (not the live one, and not the example questions above the chat)
    page.locator(f"{box} .bld-msg.assistant:not(.as-live)").filter(has_text=until).first.wait_for(timeout=timeout)
    page.wait_for_timeout(4500)  # the toast about the changes fades
    # the whole conversation in the picture, not just the bottom of the scrolled chat
    page.evaluate(f"document.querySelectorAll('{box} .as-msgs').forEach(e => e.style.maxHeight = '620px')")
    page.wait_for_timeout(300)


def dataprep(ctx):
    print("Flintbox Data Prep")
    p = open_app(ctx, "dataprep")
    p.wait_for_timeout(2500)
    step("open saved", pick_saved, p, "#dpPick")
    shot(p, "dp-top")
    shot(p, "dp-project", "#dpProj")
    shot(p, "dp-sources", "#dpSrc")
    shot(p, "dp-types", "#dpType")
    shot(p, "dp-quality", "#dpQual")
    shot(p, "dp-output", "#dpOut")
    shot(p, "dp-go", "#dpGo")
    step("prompt", lambda: (p.locator("#dpModel details").first.locator("summary").click(), p.wait_for_timeout(400)))
    shot(p, "dp-model", "#dpModel")
    step("preview", lambda: (p.click("#dpPrev"), p.wait_for_timeout(1500)))
    shot(p, "dp-result", "#dpRes")
    step("job", lambda: (p.locator("#dpJobList").get_by_text("Pump station QA").first.click(), p.wait_for_timeout(1200)))
    shot(p, "dp-job", "#dpJob")
    step("assistant", assistant, p, "#dpChat", "Review the sources I added – are they good training data?",
         "Is it enough for QLoRA")
    shot(p, "dp-assistant", "#dpChat")
    # changes that are not saved: preference type and a Hugging Face dataset
    step("preference", lambda: (p.click('#dpType [data-t="dpo"]'), p.wait_for_timeout(800)))
    shot(p, "dp-quality-pref", "#dpQual")
    step("hf", lambda: (p.click("#dpHfAdd"), p.wait_for_timeout(800)))
    shot(p, "dp-sources-hf", "#dpSrc")
    step("check model", lambda: (p.click("#dpCheck"), p.locator("#dpCheckRes .badge").wait_for(timeout=20000),
                                 p.wait_for_timeout(500)))
    shot(p, "dp-model-check", "#dpModel")
    # a real preparation with the scripted model: preference pairs from the handbook
    step("open preferences", lambda: (p.locator("#dpPick").select_option(
        label="Pump station preferences · Preference tuning (DPO / ORPO)"), p.wait_for_timeout(1500)))
    shot(p, "dp-quality-pref-setup", "#dpQual")
    step("prepare", lambda: (p.click("#dpGoBtn"),
                             p.locator("#dpGo").get_by_text("pairs").first.wait_for(timeout=120000),
                             p.wait_for_timeout(1000)))
    shot(p, "dp-running", "#dpGo")
    step("prepared", lambda: (p.locator("#dpGo .badge.ok").wait_for(timeout=240000), p.wait_for_timeout(1500)))
    shot(p, "dp-go-ready", "#dpGo")
    step("preview pref", lambda: (p.click("#dpPrev"), p.wait_for_timeout(1500), p.evaluate("""() => {
      // only the preference pairs: the text and the chat examples are shown in the first result already
      let drop = false;
      for (const e of [...document.querySelectorAll('#dpPrevBox > *')]) {
        if (e.tagName === 'H4') drop = !e.textContent.startsWith('preference/');
        if (drop) e.remove();
      } }""")))
    shot(p, "dp-result-pref", "#dpRes")
    step("pref job", lambda: (p.locator("#dpJobList .li").first.click(), p.wait_for_timeout(1200)))
    shot(p, "dp-job-pref", "#dpJob")
    p.close()


# ------------------------------------------------------------------ Flintbox Model Builder
# The training environment as the page sees it: fixed demo values (the real check would show this PC's WSL
# distributions and paths). POST switches the backend in this copy only.
BACKEND = {"backend": "windows",
           "windows": {"installed": True, "torch": "2.9.1+cu128", "cuda": True, "transformers": True, "peft": True,
                       "bitsandbytes": True, "datasets": True, "path": r"C:\Users\demo\.flintbox\train-env",
                       "gpu": {"name": "NVIDIA GeForce RTX 3060 Laptop GPU", "vram_gb": 6.0}},
           "wsl": {"available": True, "distros": ["FlintboxTrain"], "distro": "FlintboxTrain", "own": "FlintboxTrain",
                   "location": r"D:\Flintbox\WSL", "installed": True, "torch": "2.9.1+cu128", "cuda": True,
                   "gpu": "NVIDIA GeForce RTX 3060 Laptop GPU", "transformers": True, "peft": True, "bitsandbytes": True,
                   "liger_kernel": True, "fla": True, "path": "FlintboxTrain: ~/.flintbox/train-env"}}


def backend_route(route):
    if route.request.method == "POST":
        BACKEND["backend"] = (route.request.post_data_json or {}).get("backend", "windows")
        return route.fulfill(json={"backend": BACKEND["backend"], "distro": "FlintboxTrain"})
    route.fulfill(json=BACKEND)


def modelbuilder(ctx):
    print("Flintbox Model Builder")
    p = open_app(ctx, "modelbuilder")
    p.wait_for_timeout(3000)
    shot(p, "mb-start")

    step("adapt", nav, p, "training", 3000)
    step("search", lambda: (p.fill("#mfQ", "qwen3"), p.wait_for_timeout(600),
                            p.locator("#mfList .mb-mrow:not(.head)").first.wait_for(timeout=40000), p.wait_for_timeout(1500)))
    step("base", lambda: (p.locator("#mfList label.mb-mrow").filter(has_text="Qwen/Qwen3-1.7B").first.click(),
                          p.wait_for_timeout(600)))
    step("data", lambda: (p.locator("#tdF").select_option(index=1), p.wait_for_timeout(1200)))
    step("name", lambda: p.fill("#oName", "pump-assistant-2"))
    step("top", lambda: (p.locator("#trainRoot h1").evaluate("e => e.scrollIntoView({block: 'start'})"),
                         p.wait_for_timeout(400)))
    shot(p, "mb-adapt-top")
    shot(p, "mb-env", "#tEnv")
    shot(p, "mb-methods", "#tMethod")
    shot(p, "mb-base", "#tBase")
    shot(p, "mb-data", "#tData")
    shot(p, "mb-settings", "#tSet")
    shot(p, "mb-output", "#tOut")
    shot(p, "mb-go", "#tGo")
    step("wsl", lambda: (p.click('#envSeg button[data-b="wsl"]'), p.wait_for_timeout(2500)))
    shot(p, "mb-env-wsl", "#tEnv")
    shot(p, "mb-settings-wsl", "#tSet")
    step("windows", lambda: (p.click('#envSeg button[data-b="windows"]'), p.wait_for_timeout(2000)))
    step("job", lambda: (p.locator("#jobList").get_by_text("pump-assistant").first.click(), p.wait_for_timeout(1500)))
    shot(p, "mb-job", "#tJob")
    step("dpo", lambda: (p.click('#tMethod [data-m="dpo"]'), p.wait_for_timeout(1200)))
    shot(p, "mb-settings-dpo", "#tSet")
    shot(p, "mb-data-dpo", "#tData")
    step("continued", lambda: (p.click('#tMethod [data-m="continued"]'), p.wait_for_timeout(1200)))
    shot(p, "mb-settings-continued", "#tSet")
    shot(p, "mb-data-continued", "#tData")
    shot(p, "mb-runs", "#tJobs")
    step("back to qlora", lambda: (p.click('#tMethod [data-m="qlora"]'), p.wait_for_timeout(1200)))
    step("assistant", assistant, p, "#tChat", "Set up QLoRA for Qwen3-1.7B with my pump station data.",
         "Changed on the page")
    shot(p, "mb-assistant", "#tChat")

    step("new model", nav, p, "builder", 3500)
    step("folder", lambda: (p.locator("#bFolder").select_option(index=1), p.wait_for_timeout(1200)))
    shot(p, "mb-new-top")
    shot(p, "mb-new-hardware", "#bHw")
    for name, text in (("mb-new-start", "1 · How it starts"), ("mb-new-advisor", "2 · Size advisor"),
                       ("mb-new-architecture", "3 · Architecture"), ("mb-new-data", "4 · Training data"),
                       ("mb-new-training", "5 · Training"), ("mb-new-output", "6 · Output")):
        step(name, scroll_to, p, text)
        shot(p, name)
    step("build", lambda: (p.locator("#bJobList").get_by_text("pump-mini").first.click(), p.wait_for_timeout(1500)))
    shot(p, "mb-new-job", "#bJob")
    step("design assistant", assistant, p, "#bChat", "What is the best model I can train in one night?", "second night")
    shot(p, "mb-new-assistant", "#bChat")
    for mode in ("distill", "scratch"):
        step(mode, lambda m=mode: (p.click(f'#bStart [data-k="{m}"]'), p.wait_for_timeout(2500)))
        shot(p, f"mb-new-start-{mode}", "#bStart")
        shot(p, f"mb-new-arch-{mode}", "#bArch")
        shot(p, f"mb-new-advisor-{mode}", "#bAdv")

    step("mymodels", nav, p, "mymodels", 2500)
    shot(p, "mb-mymodels")
    step("engine", lambda: (p.locator(".mmcard").filter(has_text="pump-assistant").first
                            .get_by_role("button", name="Set up").first.click(), p.wait_for_timeout(7000)))
    shot(p, "mb-mymodels-engine", ".mmcard >> nth=1")
    step("evals", nav, p, "evals", 2000)
    shot(p, "mb-evals")
    step("eval run", scroll_to, p, "Difference from the base model")
    shot(p, "mb-eval-run")
    step("new set", lambda: (p.click("#evNew"), p.wait_for_timeout(1200)))
    shot(p, "mb-evals-new", "#modalRoot .modal")
    close_modal(p)
    step("insight", nav, p, "insight", 2500)
    step("insight model", lambda: (p.locator("#insRoot input").first.fill("Qwen/Qwen3-1.7B"),
                                   p.locator("#insRoot").get_by_role("button", name="Analyze").click(),
                                   p.wait_for_timeout(12000)))
    shot(p, "mb-insight-model")
    for tab, name in (("quant", "mb-insight-quant"), ("memory", "mb-insight-memory")):
        step(tab, lambda t=tab: (p.click(f'#insTabs [data-t="{t}"]'), p.wait_for_timeout(2500)))
        shot(p, name)
    step("vector space", lambda: (p.locator("#insRoot").get_by_text("Vector space", exact=True).first.click(),
                                  p.wait_for_timeout(5000),
                                  p.get_by_placeholder("A question").fill("How do I restart after a dry-run alarm?"),
                                  p.get_by_role("button", name="Show").click(), p.wait_for_timeout(4000),
                                  scroll_to(p, "Explained by the 2D view")))
    shot(p, "mb-vector-space")
    step("inspect", nav, p, "inspect", 2500)
    shot(p, "mb-inspector")
    p.close()


# ------------------------------------------------------------------ Flintbox Serve
def serve(ctx):
    print("Flintbox Serve")
    p = open_app(ctx, "serve")
    p.route("**/api/perf", lambda r: r.fulfill(json=SERVE_PERF))
    p.wait_for_timeout(2500)
    shot(p, "sv-server")
    step("offered", nav, p, "offered")
    shot(p, "sv-offered", full=False)
    step("offered engine", scroll_to, p, "A model that stays loaded")
    shot(p, "sv-offered-engine")
    step("keys", nav, p, "keys")
    shot(p, "sv-keys")
    step("edit key", lambda: (p.click('[data-edit="b"]'), p.wait_for_timeout(800)))
    shot(p, "sv-key-edit", "#modalRoot .modal")
    close_modal(p)
    step("new key", lambda: (p.click("#svNew"), p.fill("#kName", "Design department"), p.click("#kSave"), p.wait_for_timeout(1200)))
    shot(p, "sv-key-new", "#modalRoot .modal")
    close_modal(p)
    step("usage", nav, p, "usage", 1500)
    shot(p, "sv-usage")
    step("network", nav, p, "network")
    shot(p, "sv-network")
    step("encryption", scroll_to, p, "Without it, others in the same network")
    shot(p, "sv-network-2")
    p.close()


def main():
    apps = [a for a in sys.argv[1:] if a in PORTS] or list(PORTS)
    IMG.mkdir(parents=True, exist_ok=True)
    demo_data.build(DEMO, MOCK_PORT)
    procs = start_servers(apps)
    try:
        if set(apps) - {"serve"}:
            seed_knowledge(apps)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            ctx = browser.new_context(viewport=VIEW, device_scale_factor=1.5, color_scheme="dark", locale="en-US")
            ctx.route("**/api/connect/detect*", lambda r: r.fulfill(json=DETECT))
            ctx.route("**/api/**", private_models)
            ctx.route("**/api/train/backend*", backend_route)
            ctx.route("**/api/engine", engine_route)
            ctx.route("**/api/perf", lambda r: r.fulfill(json=PERF))
            ctx.route(re.compile(r"/api/serve($|/|\?)"), serve_route)
            ctx.route("**/api/share", lambda r: r.fulfill(json=SHARE))
            ctx.route(re.compile(r"/api/polystrata(/compatible)?\?"), poly_route)
            ctx.route("**/api/share/models", lambda r: r.fulfill(json=SHARE_MODELS))
            for app in apps:
                {"core": core, "rag": rag, "dataprep": dataprep, "modelbuilder": modelbuilder, "serve": serve}[app](ctx)
            ctx.unroute_all(behavior="ignoreErrors")
            browser.close()
    finally:
        for pr in procs:
            pr.terminate()
        for pr in procs:
            try:
                pr.wait(10)
            except subprocess.TimeoutExpired:
                pr.kill()
    if failures:
        print(f"\n{len(failures)} problem(s):")
        for f in failures:
            print(" -", " / ".join(x.strip() for x in f.strip().splitlines()[-2:])[:400])
        sys.exit(1)


if __name__ == "__main__":
    main()
