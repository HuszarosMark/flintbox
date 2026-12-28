# Contributing to Flintbox

Thanks for your interest in Flintbox. This page explains how to set up a development copy, run the tests, and what a
change needs before it is merged.

- Bugs and ideas: open an issue with the matching template.
- Security problems: report them privately, as [SECURITY.md](SECURITY.md) describes, never as a public issue.

## Development setup

You need Windows 10/11, Python 3.12 and [uv](https://docs.astral.sh/uv/). Node.js 20 or later is needed only for the
JavaScript tests. The desktop window needs the WebView2 runtime (part of Windows 11).

```powershell
git clone https://github.com/HuszarosMark/flintbox
cd flintbox
uv sync                                   # creates .venv with the app and the dev tools (pytest, ruff, pyinstaller)
uv run flintbox-desktop                   # Flintbox in a desktop window
uv run flintbox --app rag --port 7870     # any program in browser mode: core | rag | dataprep | modelbuilder | serve
```

A development copy uses the same data folder as an installed Flintbox (`%USERPROFILE%\.flintbox`). To keep your own
data out of the way, point it at another folder first:

```powershell
$env:FLINTBOX_HOME = "$env:TEMP\flintbox-dev"
```

The web interface (`flintbox/static/`) is plain JavaScript with no build step. Reload the window to see a change.

## Tests

| Suite | Command | What it covers |
|---|---|---|
| Python | `uv run pytest` | Configuration and the data folder, the API's local-only security layer, the session store, file tools, memory and skills, knowledge bases (extraction, chunking, search, incremental re-indexing, folder watching), the LLM response parser, connections, the Hugging Face browser, the test bench metrics, Model Builder sizing and methods, the training environment (Windows / WSL commands), Data Prep, plugins, text cleaning, background tasks |
| JavaScript | `node --test "tests/js/*.test.js"` | The Markdown renderer (escaping, links, images), the VS Code extension (activation, commands, manifest), the Data Prep page helpers and the Model Builder VRAM estimate |
| Lint | `uv run ruff check` | Undefined names, unused imports, syntax and runtime errors |

The [Tests workflow](.github/workflows/tests.yml) runs all three on every push and pull request.

Rules for tests:

- **No real data.** `tests/conftest.py` points `FLINTBOX_HOME` at a new temporary folder before `flintbox` is imported.
  Tests create the files they need under pytest's `tmp_path`. Never read from or write to a real `~/.flintbox`.
- **Whole programs.** `tests/live.py` starts real Flintbox processes with their own data folder, a scripted model and a test
  website; `test_integration.py` and `test_redteam.py` use it. Prefer a test of one function where that is enough.
- **No model, GPU or network.** Tests must not need a model server, a GPU, the training environment or the internet.
  Code that talks to one is tested through its parsing and decision logic, or with a stub.
- **Fast.** The Python suite runs in about a minute, whole programs included. A slow scenario, like the folder watcher, shortens its
  timings with `monkeypatch`.
- One test file per module, named `test_<module>.py`. A test's name says what behaviour it checks.

## Code style

- Python 3.11+ with `from __future__ import annotations`. Lines up to 120 characters.
- Keep modules self-contained. The repository layout in [README.md](README.md#repository-layout) says what lives where.
- Scripts that run inside the training environment (`*_script.py`, `hf_export.py`) must not import the `flintbox`
  package. They run in a different Python, with PyTorch.
- User-facing text (UI, errors, docs) is in English. Write it plainly and say what the user can do next.
- Keep the security rules in [SECURITY.md](SECURITY.md) intact:
  - every server listens on `127.0.0.1` only;
  - no HTML from models or files is rendered;
  - ids from the API never leave their folders.

## Database changes

The functions in `MIGRATIONS` (`store.py`, `rag.py`, `serve.py`) are applied in order and counted in the file. Append a new one;
never change, reorder or remove one that was released. Use `datafiles.add_columns` for new columns. A migration must not
commit: it runs inside a transaction that also raises the version. Add a test that starts from the old layout
(`tests/test_datafiles.py`).

## Documentation

| What | Where |
|---|---|
| Reference guides for each program | [`docs/`](docs/README.md) |
| PDF user manuals, with screenshots | [`docs/manuals/`](docs/manuals/README.md) |

Update the guide when you change behaviour. Update the manual when the change is visible in the interface;
[docs/manuals/README.md](docs/manuals/README.md) explains how to regenerate the screenshots and the PDFs.

## Commits and pull requests

- One topic per pull request. Write commit subjects in the imperative ("Add folder watching", "Fix …").
- Add user-visible changes to [CHANGELOG.md](CHANGELOG.md) under *Unreleased*.
- Fill in the pull request template.

## Releases

[VERSIONING.md](VERSIONING.md) says which change gets which number and what must hold before a release.

Maintainers release by pushing a `v<version>` tag that matches `version` in `pyproject.toml` and
`vscode/package.json`. The steps:

1. `python scripts/set_version.py X.Y.Z` writes the version into every file and dates the changelog's *Unreleased* heading;
   `tests/test_release.py` checks that they agree. Commit and tag.
2. The [release workflow](.github/workflows/release.yml) builds the installer and the `.vsix` and creates a draft
   release with `SHA256SUMS.txt`.
3. Publishing the release runs the [marketplace workflow](.github/workflows/marketplace.yml). It checks the `.vsix`
   against the checksums and publishes it to the Visual Studio Marketplace with Trusted Publishing.

The details are in [docs/signing.md](docs/signing.md) and [docs/vscode.md](docs/vscode.md#publishing).

## License

By contributing, you agree that your contributions are licensed under the [MIT License](LICENSE).
