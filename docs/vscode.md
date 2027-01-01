# Flintbox for VS Code

The VS Code extension puts Flintbox's agent in a VS Code side panel. This document covers how it works and how to build
and develop it. Installing and using it is covered in the extension's own guide, [vscode/README.md](../vscode/README.md),
which VS Code also shows on the extension's page.

## Contents

- [Overview](#overview)
- [Headless server](#headless-server)
- [Session settings](#session-settings)
- [Security model](#security-model)
- [Editor integration](#editor-integration)
- [Building the .vsix](#building-the-vsix)
- [Publishing](#publishing)
- [Developing](#developing)
- [Limitations](#limitations)

## Overview

```
VS Code ──────────────────────────────────────────────┐
│ extension host: extension.js                        │
│   starts the server, editor context, diffs, opening │
│ webview: media/chat.js  ── HTTP + WebSocket ──┐     │
└───────────────────────────────────────────────│─────┘
                                                ▼
              Flintbox.exe --headless --port P --parent-pid <extension host>
              (the Flintbox server: agent, tools, models, ~/.flintbox)
```

- The extension does not contain an agent. It is a client of the same server the Flintbox app uses, so tools, providers,
  the Flintbox engine, MCP servers, skills, memory and knowledge bases behave as they do in the app.
- The chat panel talks to the server directly, over the same REST and WebSocket API as the Flintbox app's chat.
- The extension host handles the parts that need VS Code: starting the server, reading the editor and the Problems
  list, showing diffs, and opening files.

## Headless server

```
Flintbox.exe --headless [--port N] [--parent-pid PID]
```

Any of the program executables accepts `--headless`. It ends with the process `PID`, and when the Flintbox installer asks for
it by writing `headless-stop` into the data folder, so that an update can replace the files. In this mode:

- No window opens, and the single-instance check is skipped, so it runs alongside an open Flintbox app.
- It serves the Flintbox (core) server on `127.0.0.1:N`. Without `--port` it takes the first free port from 7895 upwards.
- Once the server answers, it prints `FLINTBOX_SERVER_READY http://127.0.0.1:N`. The installed executables have no
  console, so their output goes to `~/.flintbox/logs/flintbox-headless.log` instead. Run from source, it goes to the console
  (and to the extension's *Flintbox* output channel).
- With `--parent-pid`, it checks the parent process every second and exits within about a second after the parent ends. Without it, the server runs until it is stopped.
- The bundled tools are put on `PATH` and child processes join a job object, as in the app, so commands and engine
  models stop with the server.

The extension passes a free port and the extension host's process ID. It waits for `GET /api/config` to answer
(up to 60 seconds), and stops the process with *Flintbox: Restart the Flintbox server* or when VS Code closes.

Both the app and a headless server use the same data folder (`~/.flintbox`). Chats, settings and models are shared.
SQLite serialises the writes. Do not continue the same chat in the app and in VS Code at the same time: each server
would run its own turn on it.

## Session settings

The extension creates each chat with `POST /api/sessions`:

```json
{ "workspace": "C:\\src\\project", "client": "vscode",
  "permission_mode": "ask", "file_scope": "workspace", "web": true,
  "model": { "provider": "engine", "model": "qwen3-coder-30b" } }
```

The panel's top bar changes them with `PATCH /api/sessions/{id}` `{"meta": {...}}`. The panel waits for pending
saves before it sends the next message, so a message always runs under the setting shown.

| Meta key | Values | Effect |
|---|---|---|
| `permission_mode` | `plan`, `ask`, `auto_edit`, `yolo` | As in the app. See [Flintbox › Permission modes](flintbox.md). |
| `file_scope` | `workspace`, `machine` (default when absent) | `workspace`: write tools are refused outside the working folder, and `exec`/`mcp` tools ask even in *Fully automatic*. |
| `web` | `true` (default when absent), `false` | `false`: the web tools are removed from the model's tool list, in the main agent and in research subagents. |
| `thinking` | `auto`, `on`, `off` (absent: the default of Flintbox's settings) | Whether the model thinks before it answers. `auto` leaves it to the model's own template. |
| `model` | `{provider, model}` or absent | The chat's model. Absent (or `null`): the model active in the Flintbox app, read on every turn. |
| `model_pinned` | `true` / absent | Set by the panel when the user chose the model. A chat without it follows the Flintbox app; the panel clears a `model` recorded without it (chats of 0.13.0–0.13.4). |
| `client` | free text | Who created the chat. `vscode` for the extension. Informational only. |

Messages are sent over the WebSocket as `{"type": "send", "content", "display", "images"}`:

- `content` is what the model receives. The panel appends the editor context to it in an
  `<editor_context>…</editor_context>` block.
- `display` (optional) is what the chat history shows, the user's own text. Without it, `content` is shown.
- `images` is a list of `data:` URLs.

The *Guard* menu is not a session setting: it reads `GET /api/security` and changes `security.injection_guard` in the configuration
(`PUT /api/config`), so it applies to all conversations, also in the Flintbox app. Levels that an organization's policy does not allow cannot be chosen.

All other events are the same as in the app (`text`, `thinking`, `tool_call`, `tool_result`, `approval`, `approval_done` (answered, or allowed by a changed mode), `clarify`,
`files_changed`, `usage`, `turn_end` and the rest).

## Security model

- **File scope is enforced by the server**, in the agent's permission check, before approval is asked. A client
  cannot bypass it by answering approvals. The check resolves the target path, so `..` and absolute paths are covered.
- **Commands are not sandboxed.** In *Edit files freely*, and in *Fully automatic* with `workspace` scope, a command runs without asking if it stays in the folder: it names no path outside it (absolute, `..`, `~`, `$env:`/`%VAR%`) and is not risky (recursive delete, package install or removal, download, `git push`/`reset --hard`/`clean`, stopping processes, registry, system or environment settings, administrator rights). Other commands ask, and the card says why.
  The check (`flintbox/cmdcheck.py`) reads the command text only: a script the command starts is not inspected. *Ask*
  mode asks before every command.
- **Reads are not limited**, except credential files (`.env`, SSH keys, cloud credentials, browser profiles…), which
  always ask. After the conversation has read web pages or MCP results, commands, writes to files that run code,
  MCP tools, memory and unknown web addresses ask first: see [Security](security.md#prompt-injection-guard).
- **Access token.** The extension starts its server with a fresh random token in the server's environment and sends
  it with every request (`X-Flintbox-Token`, and `?token=` on the WebSocket). With `flintbox.serverUrl` it reads
  `~/.flintbox/.api-token`. Other programs and users on the computer cannot drive the server.
- **Network.** The server listens on `127.0.0.1` only. Browser requests are accepted from:
  - `vscode-webview://` origins (CORS for HTTP; checked on WebSocket upgrade);
  - local origins (`127.0.0.1`, `localhost`, `::1`), which the Flintbox apps use;
  - clients that send no `Origin` header (non-browser clients).

  A WebSocket opened by any other web page is closed at once with code 4403. The API takes JSON bodies, which browsers send
  only after a CORS preflight, so other pages cannot call it either.
- **Webview.** The panel runs with a strict content security policy: scripts only from the extension with a nonce,
  connections only to `127.0.0.1` and `localhost`.

## Editor integration

| Feature | How |
|---|---|
| Editor context | The active editor's full path, language, cursor line, unsaved flag and selection (up to 20 000 characters). Only `file:` documents. |
| Problems | `vscode.languages.getDiagnostics` for the open file: errors and warnings, up to 200, as `path:line:col severity: message`. |
| Diff before approval | For `write_file` and `edit_file`, the extension builds the proposed text and opens `vscode.diff` between the file on disk and a read-only `flintbox-proposed:` document. A new file is diffed against an empty one. |
| Open a changed file | Opens it in a preview editor, at a line when given. |
| Undo | `POST /api/sessions/{id}/rewind {"turn": N}` restores the files changed in turn N and later from Flintbox's snapshots. |
| Show changes | `GET /api/sessions/{id}/before?turn=N&path=P` returns the file as it was before turn N first changed it. The extension diffs it against the file now. |
| Unsaved files | Before each message, the extension saves the unsaved `file:` documents inside the working folder (`flintbox.saveBeforeSend`). After a write or edit, if that file's editor has unsaved changes (typed during the turn), it warns and offers *Compare* or *Load Flintbox's version*. |

## Building the .vsix

```powershell
uv run python packaging/vsix.py
```

- Writes `build/installer/flintbox-<version>.vsix`. `packaging/build.ps1` runs it after the installer.
- The script copies `flintbox/static/md.js` into `vscode/media` first, so the panel renders Markdown the same way as the app.
- It fails if `vscode/package.json` and `pyproject.toml` have different versions. The extension and Flintbox are
  released together. The extension works with Flintbox 0.17.0 or later; newer functions need the same version on both sides.
- The package is written directly as a zip in the VSIX format, so no Node.js or `vsce` is needed. It contains
  only the files listed in the script. Its manifest carries the same properties `vsce package` writes (links,
  branding, pricing, extension kind), so the Marketplace takes it as it is.

## Publishing

The extension is published as **Flintbox**, ID `flintbox.flintbox` (publisher `flintbox`), to the
[Visual Studio Marketplace](https://marketplace.visualstudio.com/items?itemName=flintbox.flintbox). Publishing to
[Open VSX](https://open-vsx.org/) (VSCodium, Cursor and other editors based on VS Code) is prepared but not switched on; there the
`.vsix` of the release can be installed by hand.

`.github/workflows/marketplace.yml` publishes when a GitHub release is published, or by hand for a tag:

1. It downloads `flintbox-<version>.vsix` from the release and checks it against the release's `SHA256SUMS.txt`, so the
   registries get exactly the file attached to the release.
2. `vsce publish --oidc` (Visual Studio Marketplace) and `ovsx publish --trusted-publishing` (Open VSX). No access
   token is stored: both registries trust this workflow through GitHub's OIDC token (*Trusted Publishing*).
   A version that is already published is skipped.

Each registry is switched on by a repository variable once its trusted publisher is registered:

| Registry | One-time setup | Variable |
|---|---|---|
| Visual Studio Marketplace | Create the publisher `flintbox` at [marketplace.visualstudio.com/manage](https://marketplace.visualstudio.com/manage). On the publisher, under *Trusted Publishing*, add a policy: owner `HuszarosMark`, repository `flintbox`, workflow `marketplace.yml`, no environment. | `VSCE_PUBLISH=true` |
| Open VSX | Sign in at [open-vsx.org](https://open-vsx.org/) with GitHub and sign the Eclipse publisher agreement (*Settings › Profile*). Create the namespace `flintbox` (*Settings › Namespaces*). Under *Settings › Trusted publishers*, add this repository and `marketplace.yml`. | `OVSX_PUBLISH=true` |

The Marketplace retires global personal access tokens on 27 January 2027; Trusted Publishing does not depend on them.

## Developing

Run the extension from source against Flintbox from source:

1. In VS Code user settings (or a separate profile), set `flintbox.serverCommand`, for example:

   ```
   cd /d C:\src\flintbox && .venv\Scripts\python.exe -m flintbox.desktop --headless --port {port} --parent-pid {pid}
   ```

   `{port}` and `{pid}` are replaced. The command runs in `cmd.exe`. Add `set "FLINTBOX_HOME=…" &&` to use a separate
   data folder.

2. Start VS Code with the extension loaded from the folder:

   ```powershell
   code --extensionDevelopmentPath C:\src\flintbox\vscode C:\some\project
   ```

3. After changing `media/*`, run *Developer: Reload Webviews*. After changing `extension.js`, reload the window.

Alternatively, set `flintbox.serverUrl` to a server you started yourself, for example with
`python -m flintbox.desktop --headless --port 7896`.

The server-side parts are in `flintbox/desktop.py` (`headless()`), `flintbox/server.py` (session meta, `display`, CORS
and the WebSocket origin check) and `flintbox/agent.py` (`permit()` and `active_tools()`).

## Limitations

- **Windows only**, like Flintbox. The extension looks for the server executable in the Flintbox install folder.
- **No remote workspaces.** Over Remote-SSH, WSL or Dev Containers, the extension would run on the remote side
  while Flintbox is installed locally. This is not supported.
- **Undo** uses Flintbox's snapshots, not the editor's undo history.
- **Terminal and debugger.** Commands run in Flintbox's own shell, with their output in the chat. They do not run in
  a VS Code terminal, and the Debug API is not used.
