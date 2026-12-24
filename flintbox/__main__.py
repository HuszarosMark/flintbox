import argparse
import logging
import threading
import webbrowser


def main():
    ap = argparse.ArgumentParser(prog="flintbox", description="Flintbox – local agent harness")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=7860)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--verify-audit", metavar="FILE", help="check an audit log file's hash chain and exit")
    ap.add_argument("--check-plugin", metavar="DIR", help="check a plugin folder (see docs/plugins.md) and exit")
    ap.add_argument("--app", choices=["core", "rag", "dataprep", "modelbuilder", "serve", "lora", "builder"], default="core",
                    help="core = Flintbox, rag = Flintbox RAG, dataprep = Flintbox Data Prep, modelbuilder = Flintbox Model Builder, serve = Flintbox Serve "
                         "(lora and builder: the programs it replaced)")
    a = ap.parse_args()
    if a.verify_audit:
        from . import audit
        r = audit.verify(a.verify_audit)
        print(f"{a.verify_audit}: {r['lines']} lines, " + ("chain intact" if r["ok"] else f"BROKEN at line {r['first_bad']}"))
        raise SystemExit(0 if r["ok"] else 1)
    if a.check_plugin:
        from pathlib import Path

        from . import plugins
        found, problems = plugins.check(Path(a.check_plugin))
        for kind, items in found.items():
            if items:
                print(f"{kind}: " + ", ".join(x if isinstance(x, str) else x["name"] for x in items))
        print("\n".join(f"problem: {p}" for p in problems) or "no problems")
        raise SystemExit(1 if problems else 0)
    from . import apps, auth, bundled

    apps.set_app(a.app)
    bundled.setup_path()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    import uvicorn

    url = f"http://{a.host}:{a.port}"
    login = f"{url}/auth?token={auth.token()}"  # the API needs the access token; this link sets the page's cookie
    if not a.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(login)).start()
    print(f"\n  Flintbox running at {url}\n  Open it with the access token (do not share this link): {login}\n")
    uvicorn.run("flintbox.server:app", host=a.host, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
