import argparse
import logging
import threading
import webbrowser


def main():
    ap = argparse.ArgumentParser(prog="flintbox", description="Flintbox – local agent harness")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=7860)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--app", choices=["core", "rag", "dataprep", "modelbuilder", "lora", "builder"], default="core",
                    help="core = Flintbox, rag = Flintbox RAG, dataprep = Flintbox Data Prep, modelbuilder = Flintbox Model Builder "
                         "(lora and builder: the programs it replaced)")
    a = ap.parse_args()
    from . import apps, bundled

    apps.set_app(a.app)
    bundled.setup_path()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    import uvicorn

    url = f"http://{a.host}:{a.port}"
    if not a.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    print(f"\n  Flintbox running at {url}\n")
    uvicorn.run("flintbox.server:app", host=a.host, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
