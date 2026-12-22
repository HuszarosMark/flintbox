"""Take the screenshots for the user manuals.

Builds the synthetic demo data, starts the scripted model server and the four programs in browser mode on it, then
drives them with Playwright in a headless Microsoft Edge and saves PNGs to docs/manuals/images/. Nothing here touches
the real ~/.flintbox: the programs run with FLINTBOX_HOME pointing at build/manual-demo/home.

    uv run --with playwright python scripts/manuals/capture.py            # all programs
    uv run --with playwright python scripts/manuals/capture.py rag lora   # only some

Needs Microsoft Edge (part of Windows); Playwright does not download a browser for this.
"""
from __future__ import annotations

import json
import os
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
PORTS = {"core": 7951, "rag": 7952, "lora": 7953, "builder": 7954}
VIEW = {"width": 1440, "height": 900}

sys.path.insert(0, str(HERE))
import demo_data  # noqa: E402

# Paths shown in the interface are replaced before each screenshot, so the manuals show neutral example folders.
MASK = [
    (str(DEMO / "home"), r"C:\Users\demo\.flintbox"),
    (str(DEMO / "work"), r"D:\Projects"),
    (str(DEMO / "shared"), r"D:\Shared"),
    (str(DEMO), r"D:\Demo"),
    (str(Path.home()), r"C:\Users\demo"),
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


def private_models(route):
    if route.request.method != "GET" or "/api/connect/detect" in route.request.url:
        return route.fallback()
    r = route.fetch()
    body = r.text()
    for a, b in PRIVATE_MODELS.items():
        body = body.replace(f"{a}:latest", b).replace(a, b)
    route.fulfill(response=r, body=body)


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
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read() or b"null")


def start_servers(apps: list[str]) -> list[subprocess.Popen]:
    env = {**os.environ, "FLINTBOX_HOME": str(DEMO / "home"), "PYTHONIOENCODING": "utf-8"}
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
    app = next(a for a in ("rag", "core", "lora", "builder") if a in apps)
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
    page.goto(f"http://127.0.0.1:{PORTS[app]}/")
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


def close_modal(page: Page):
    if page.locator("#modalRoot .close").count():
        page.click("#modalRoot .close")
        page.wait_for_timeout(300)


def hub_search(page: Page, q: str = "Qwen/Qwen3"):
    """The Models page, searched for a well-known family (the trending list changes by the hour)."""
    nav(page, "hub", 2500)
    box = page.locator('#hubRoot input[placeholder^="Search"]').first
    box.fill(q)
    box.press("Enter")
    page.wait_for_timeout(3000)
    page.locator("#hubRoot").get_by_text("Downloads", exact=True).first.click()
    page.wait_for_timeout(4000)
    # third-party fine-tunes with edgy names come and go in the results; the manual shows the plain models
    page.evaluate("""() => document.querySelectorAll('#hubRoot .li, #hubRoot .card, #hubRoot [class*=row]').forEach(e => {
      if (/abliterat|uncensor|heretic/i.test(e.textContent) && e.textContent.length < 400) e.remove(); })""")


def scroll_to(page: Page, text: str):
    """Scroll the page so that the first element with this text is at the top."""
    page.get_by_text(text, exact=False).first.evaluate("e => e.scrollIntoView({block: 'start'})")
    page.wait_for_timeout(400)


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
    for tab in ("context", "files", "memory"):
        step(f"tab {tab}", lambda t=tab: (p.click(f'#rtabs [data-t="{t}"]'), p.wait_for_timeout(800)))
        shot(p, f"core-panel-{tab}", "#right")
    step("plan tab", lambda: p.click('#rtabs [data-t="plan"]'))
    shot(p, "core-panel-plan", "#right")
    step("slash", lambda: (p.click("#input"), p.keyboard.type("/"), p.wait_for_timeout(700)))
    shot(p, "core-slash", "#composer", pad=8)
    p.fill("#input", "")
    shot(p, "core-composer", ".composer-wrap")

    for sec in ("models", "soul", "personas", "secrets", "engine", "advanced"):
        step(f"settings {sec}", settings, p, sec)
        if sec == "engine":
            step("engine wait", lambda: p.get_by_text("Searching").first.wait_for(state="hidden", timeout=60000))
        shot(p, f"core-settings-{sec}", "#modalRoot .modal")
    step("add connection", lambda: (settings(p, "models"), p.click("#cAdd"), p.wait_for_timeout(2500)))
    shot(p, "core-connect-wizard", "#modalRoot .modal")
    close_modal(p)
    close_modal(p)

    step("extensions", nav, p, "extensions", 4000)
    shot(p, "core-extensions")
    step("hub", hub_search, p)
    shot(p, "core-hub")
    p.close()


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
    step("kb watch", lambda: (p.locator("#kWatch").evaluate("e => e.click()"), p.wait_for_timeout(7000),
                              p.locator("#kbList").get_by_text("Pump station handbook").first.click(),
                              p.wait_for_timeout(1500)))
    shot(p, "rag-kb-watch", "#kbDetail")
    step("kb new", lambda: (p.click("#kbNew"), p.wait_for_timeout(1200)))
    shot(p, "rag-kb-new", "#modalRoot .modal")
    close_modal(p)
    step("settings", settings, p, "models")
    shot(p, "rag-settings-models", "#modalRoot .modal")
    close_modal(p)
    p.close()


# ------------------------------------------------------------------ Flintbox LoRA
def lora(ctx):
    print("Flintbox LoRA")
    p = open_app(ctx, "lora")
    p.wait_for_timeout(4000)  # the training environment check runs the environment's Python once
    shot(p, "lora-training")
    shot(p, "lora-env", "#tEnv")
    step("quick", lambda: (p.locator("#qDs").select_option("pump-station-qa"), p.wait_for_timeout(500)))
    step("quick model", lambda: (p.locator("#qModels label").filter(has_text="Qwen/Qwen3-1.7B").first.click(),
                                 p.wait_for_timeout(500)))
    step("quick name", lambda: p.fill("#qName", "pump-assistant"))
    shot(p, "lora-quick", "#tQuick")
    step("adv", lambda: (p.locator("#tAdv summary").first.click(), p.wait_for_timeout(600)))
    shot(p, "lora-advanced", "#tAdv") if p.locator("#tAdv").count() else None
    shot(p, "lora-datasets", "#tDs") if p.locator("#tDs").count() else None
    step("job", lambda: (p.locator("#tJobs").get_by_text("pump-assistant").first.click(), p.wait_for_timeout(1500)))
    shot(p, "lora-jobs", "#tJobs")
    shot(p, "lora-job", "#tJob")
    step("kb dataset", lambda: (scroll_to(p, "Quick LoRA"), p.get_by_text("Generate from a knowledge base").first.click(),
                                p.wait_for_timeout(1000)))
    shot(p, "lora-from-kb", "#modalRoot .modal")
    close_modal(p)
    step("mymodels", nav, p, "mymodels", 2500)
    shot(p, "lora-mymodels")
    step("evals", nav, p, "evals", 2000)
    shot(p, "lora-evals")
    step("eval run", scroll_to, p, "Difference from the base model")
    shot(p, "lora-eval-run")
    step("insight", nav, p, "insight", 2500)
    shot(p, "lora-insight")
    step("insight model", lambda: (p.locator("#insRoot input").first.fill("Qwen/Qwen3-1.7B"),
                                   p.locator("#insRoot").get_by_role("button", name="Analyze").click(),
                                   p.wait_for_timeout(12000)))
    shot(p, "lora-insight-model")
    step("vector space", lambda: (p.locator("#insRoot").get_by_text("Vector space", exact=True).first.click(),
                                  p.wait_for_timeout(5000),
                                  p.get_by_placeholder("A question").fill("How do I restart after a dry-run alarm?"),
                                  p.get_by_role("button", name="Show").click(), p.wait_for_timeout(4000),
                                  scroll_to(p, "Explained by the 2D view")))
    shot(p, "lora-vector-space")
    step("inspect", nav, p, "inspect", 2500)
    shot(p, "lora-inspector")
    step("hub", hub_search, p)
    shot(p, "lora-hub")
    p.close()


# ------------------------------------------------------------------ Flintbox LLM Builder
def builder(ctx):
    print("Flintbox LLM Builder")
    p = open_app(ctx, "builder")
    p.wait_for_timeout(3000)
    shot(p, "builder-top")
    shot(p, "builder-hardware", "#bHw")
    for name, text in (("builder-start", "1 · How it starts"), ("builder-advisor", "2 · Size advisor"),
                       ("builder-architecture", "3 · Architecture"), ("builder-data", "4 · Training data"),
                       ("builder-quality", "Data quality"), ("builder-training", "5 · Training"),
                       ("builder-output", "6 · Output")):
        step(name, scroll_to, p, text)
        shot(p, name)
    step("builds", lambda: scroll_to(p, "Builds"))
    step("open build", lambda: (p.locator("#bJobList").get_by_text("pump-mini").first.click(), p.wait_for_timeout(1500)))
    shot(p, "builder-job", "#bJob")
    step("assistant", lambda: (p.fill("#bcIn", "What is the best model I can train in one night?"), p.click("#bcSend"),
                               p.get_by_text("second night").first.wait_for(timeout=20000), p.wait_for_timeout(600)))
    shot(p, "builder-assistant", "#bChat")
    step("mymodels", nav, p, "mymodels", 2500)
    shot(p, "builder-mymodels")
    step("inspect", nav, p, "inspect", 2500)
    shot(p, "builder-inspector")
    p.close()


def main():
    apps = [a for a in sys.argv[1:] if a in PORTS] or list(PORTS)
    IMG.mkdir(parents=True, exist_ok=True)
    demo_data.build(DEMO, MOCK_PORT)
    procs = start_servers(apps)
    try:
        seed_knowledge(apps)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            ctx = browser.new_context(viewport=VIEW, device_scale_factor=1.5, color_scheme="dark", locale="en-US")
            ctx.route("**/api/connect/detect*", lambda r: r.fulfill(json=DETECT))
            ctx.route("**/api/**", private_models)
            for app in apps:
                {"core": core, "rag": rag, "lora": lora, "builder": builder}[app](ctx)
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
