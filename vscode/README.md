# Flintbox for VS Code

Flintbox's agent as a chat panel in VS Code. It works with your local or open-weight models: it writes and edits code, runs PowerShell, searches the web and reads images, and your permission settings decide what it may do without asking.

The extension is the VS Code side of [Flintbox](https://github.com/HuszarosMark/flintbox), a free, open-source (MIT) Windows desktop suite for running, grounding, fine-tuning and building open-weight language models on your own hardware. The extension starts a headless Flintbox server from your installed Flintbox and talks to it over `127.0.0.1`. The models, providers, MCP servers, skills, memory and knowledge bases are the ones you set up in the Flintbox app. Nothing is sent anywhere except to the model servers you configure.

## Requirements

- **Windows** and the **Flintbox app, 0.17.0 or later**. Download `Flintbox-Setup-<version>.exe` from the [latest release](https://github.com/HuszarosMark/flintbox/releases/latest) and run it; it needs no administrator rights. If Flintbox is missing, the panel shows these steps with a *Download Flintbox* button.
- The default install folder is `%LOCALAPPDATA%\Programs\Flintbox`. If yours is elsewhere, use *Flintbox is installed elsewhere…* in the panel, or set `flintbox.installPath`.
- A model set up in Flintbox (*Settings › Providers*, or the built-in Flintbox engine): llama.cpp, Ollama, LM Studio, vLLM or any OpenAI-compatible server, also on another PC in your network.
- To read images, a vision model. For a Flintbox engine model this means a GGUF with its `mmproj` projector loaded. A text-only model cannot read images.

## Install

1. Install the Flintbox app (see above).
2. In VS Code, open the Extensions view (`Ctrl+Shift+X`), search for **Flintbox** and click *Install*. The extension is also on [Open VSX](https://open-vsx.org/), for VSCodium, Cursor and other VS Code–based editors.
   Without a marketplace: download `flintbox-<version>.vsix` from the [release](https://github.com/HuszarosMark/flintbox/releases/latest), then in the Extensions view **…** › **Install from VSIX…**.
3. Click the Flintbox icon in the activity bar.

## Using it

| | |
|---|---|
| **Working folder** | The open folder (the first one in a multi-root workspace). With no folder open, Flintbox works in your home folder. |
| **Editor context** | With *Editor context* ticked, each message carries the open file's name, the cursor line and the selected text. The chat shows only what you typed. |
| **Ask about the selection** | `Ctrl+Alt+K`, or right-click › *Flintbox: Ask about the selection*. |
| **Problems** | The *Problems* button adds the open file's errors and warnings to your message. |
| **Images** | Paste them (`Ctrl+V`), drop them on the panel, or use *Image*. |
| **Approvals** | A file change opens as a diff (current ↔ proposed) before you decide. *Allow* runs it once, *Always in this chat* stops asking for that tool (for commands: only for those that stay in the folder and are not risky), *Deny* refuses it. Add a note to tell Flintbox why. |
| **Changed files** | After each turn Flintbox lists the files it changed. Click one to open it, or *show changes* for a diff of what the turn changed. *Undo these changes* restores every file changed in that turn, and in later turns, to how it was before. |
| **Unsaved files** | Flintbox works on the files on disk. Before each message the folder's unsaved files are saved (`flintbox.saveBeforeSend`), so Flintbox sees what you see and your editor shows Flintbox's changes. If you edit a file while Flintbox changes it, VS Code offers to compare the two. |
| **History** | The history button in the panel title lists the chats of the open folder. |

Undo works through Flintbox's own file snapshots, not VS Code's `Ctrl+Z`: Flintbox writes the files to disk, so the editor's undo history does not contain its changes.

## Settings

The model, permission mode, file access and web switch are also in the panel's top bar. A change there applies to the current chat and becomes the default for new chats.

**Model.** The default, *Same as Flintbox app*, uses the model chosen in the Flintbox app and follows it when you switch there – for example to a model served by another PC on your network. Choose a model in the list to keep that model for the chat instead.

**Guard.** *Strict*, *standard* or *off*: when commands and other risky actions ask because the chat has read a web page or an MCP result. This is Flintbox's own setting: a change here applies to all conversations, also in the Flintbox app. VS Code asks before the guard is switched off.

**Thinking.** *Auto*, *on* or *off* decides for this chat whether the model thinks before it answers. *Off* is much faster. It works with llama.cpp, PolyStrata, vLLM and Flintbox Serve, for models that can think. New chats start with the default from the Flintbox app (*Settings › Advanced*).

| Setting | Default | |
|---|---|---|
| `flintbox.fileAccess` | `workspace` | `workspace`: files are created and changed only inside the working folder. `machine`: anywhere on this computer. |
| `flintbox.permissionMode` | `ask` | `plan` (read only), `ask` (every change and command asks), `auto_edit` (changes and commands that stay inside the folder run; others ask), `yolo` (asks only when the guard does). |
| `flintbox.webAccess` | `true` | Web search and reading web pages. Off: the web tools are not offered to the model at all. |
| `flintbox.includeEditorContext` | `true` | Send the open file and selection with each message. |
| `flintbox.saveBeforeSend` | `true` | Save the open folder's unsaved files before each message. Off: Flintbox does not see unsaved edits, and saving an editor after Flintbox changed the file overwrites Flintbox's change. |
| `flintbox.installPath` | empty | Flintbox's install folder. |
| `flintbox.serverUrl` | empty | Use a Flintbox server that is already running, for example the Flintbox app's own at `http://127.0.0.1:7860`, instead of starting one. |
| `flintbox.serverCommand` | empty | For developers: a command that starts a headless Flintbox server, for example from source. `{port}` and `{pid}` are replaced. |

### What "working folder only" means

The server enforces the file-access setting, not the panel:

- A file write or edit outside the folder is refused before it runs. It is not offered for approval.
- **Commands are checked, not sandboxed.** In *Edit files freely*, and in *Fully automatic* with `workspace`, a command runs without asking if it stays in the folder: it names no path outside it (absolute, `..`, `~`, `$env:`/`%VAR%`) and is not risky (recursive delete, package install or removal, download, `git push`/`reset --hard`/`clean`, stopping processes, registry, system or environment settings, administrator rights). Other commands ask, and the card says why. The check reads the command text; it cannot see what a script it starts will do. Use *Ask* mode to approve every command.
- Reading is not limited, except files with passwords or keys (`.env`, SSH keys, cloud credentials…), which always ask: Flintbox may read files outside the folder (for example a library's source) in every mode.
- **Prompt-injection guard.** After the chat has read a web page or an MCP result, commands, writes to files that run code, MCP tools that change things, saving memory and unknown web addresses ask first, also in *Fully automatic*. See the [security guide](https://github.com/HuszarosMark/flintbox/blob/main/docs/security.md).
- **A folder cannot change these settings.** Permission mode, file access, web access and the server settings are read from your user settings only, so a repository's `.vscode/settings.json` cannot loosen them or run a program. The extension stays off in untrusted (Restricted Mode) workspaces.

`machine` mode with `yolo` gives the model free rein over your account. Use it only with a model and a task you trust.

## Commands

| Command | |
|---|---|
| Flintbox: New chat | Starts a new chat in the working folder. |
| Flintbox: Open an earlier chat | Lists the chats of this folder. |
| Flintbox: Ask about the selection | Focuses the chat with the selection as context. |
| Flintbox: Add problems of the open file to the chat | Same as the *Problems* button. |
| Flintbox: Restart the Flintbox server | Stops the server and starts a new one. |
| Flintbox: Show the server log | The server's output and startup errors. |
| Flintbox: Download the Flintbox app | Opens the latest Flintbox release. |

## How it works

When the panel first opens, the extension runs `Flintbox.exe --headless --port <free port> --parent-pid <VS Code>`. The server listens only on `127.0.0.1`, accepts only requests with a random access token that the extension gives it at every start, and exits when VS Code closes. With `flintbox.serverUrl`, the token of the running Flintbox is read from `~/.flintbox/.api-token`. The chat uses the same HTTP and WebSocket API as the Flintbox app, and its chats are stored with Flintbox's other chats (in `~/.flintbox/flintbox.db`), so a VS Code chat can also be opened in the Flintbox app.

The server accepts browser requests only from VS Code webviews (`vscode-webview://`) and from Flintbox's own pages, so other web pages cannot drive it.

## Troubleshooting

| Problem | What to do |
|---|---|
| *Flintbox is not installed* | Install Flintbox 0.13.0 or later, or set `flintbox.installPath`. |
| *The Flintbox server did not start* | Look at `%USERPROFILE%\.flintbox\logs\flintbox-headless.log`, and at *Flintbox: Show the server log*. An older Flintbox (before 0.13.0) has no headless mode and opens a window instead: update it. |
| No models in the list | Set up a provider or an engine model in the Flintbox app first. |
| The chat uses a different model than the Flintbox app | The chat has its own model chosen in the list. Pick *Same as Flintbox app*. |
| The model ignores images or says it cannot see them | The model has no vision. Use a vision model with its `mmproj`. |
| A command asks in *Edit files freely* or *Fully automatic* | The command leaves the folder or is risky; the card says which. Such a command asks every time. |
| Flintbox says it changed a file, but the editor shows the old text | The editor had unsaved changes, so VS Code did not reload it. Keep `flintbox.saveBeforeSend` on, or use *File: Revert File* to load the version on disk. |
