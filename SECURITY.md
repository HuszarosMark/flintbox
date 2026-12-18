# Security

Flintbox is an agent: a language model decides which tools to call, and those tools read files, change files, run
PowerShell and fetch web pages on your machine, under your user account. This page says what stands between the
model and your machine, what does not, and how to report a problem.

## Reporting a vulnerability

Use GitHub's private vulnerability reporting on this repository (*Security › Report a vulnerability*). Please do not
open a public issue for a security problem. Include the Flintbox version, what an attacker controls (a web page, a file
in the working folder, a plugin marketplace, a model's output…) and the steps to reproduce.

## What Flintbox protects against

- **Web pages in your browser.** Every Flintbox program serves its interface and API on `127.0.0.1` only. Requests whose
  `Host` is not `127.0.0.1` / `localhost` / `[::1]` are refused (DNS rebinding), and so are state-changing requests
  and WebSockets whose `Origin` is a foreign web page. CORS is opened only for VS Code webviews.
- **Path tricks in the API.** Request paths with `..`, `.` or backslash segments are refused; ids from the API never
  leave their folders.
- **A folder you open in VS Code.** The extension's settings that choose which program runs (`flintbox.serverCommand`,
  `flintbox.installPath`), which server is trusted (`flintbox.serverUrl`) and what Flintbox may do (`flintbox.permissionMode`,
  `flintbox.fileAccess`, `flintbox.webAccess`) are read from your user settings only; a folder's `.vscode/settings.json`
  cannot change them. The extension does not run in untrusted (Restricted Mode) workspaces.
- **Plugin marketplaces.** Names and paths in a marketplace file must be plain names inside the marketplace; git
  addresses must be `https://`, `ssh://` or `git@` and are passed after `--`.
- **Model output in the chat.** Answers are rendered from Markdown with all HTML escaped. Images in an answer are
  shown as links and never loaded by themselves, so a steered model cannot send data away just by answering.
- **Writes outside the working folder** are refused before any approval when file access is limited to the folder
  (the VS Code default). Paths are resolved first, so `..` and links do not get around it.

## What it does not protect against

- **Other programs and users on the same computer.** The local server has no password. Any program that can reach
  `127.0.0.1` can drive Flintbox with your rights. Do not run Flintbox on a machine shared with people you do not trust.
- **Prompt injection.** A web page, file, tool result or MCP server can contain text that tries to steer the model.
  - Reading files is not limited to the working folder, in any mode.
  - The web tools (`web_search`, `web_fetch`) never ask; a steered model could put data into a web address it
    fetches. Turn web access off for work on sensitive data.
  - Memory and skills are saved without asking and are loaded into later conversations.
- **Commands are checked, not sandboxed.** In *Auto-edit* (and YOLO with *This folder only*) a command runs without
  asking if its text names no path outside the folder and matches no risky pattern (`flintbox/cmdcheck.py`). The check
  reads the command text only: a script it starts can do anything your account can. Use *Ask* mode to approve
  every command.
- **YOLO with whole-computer access** gives the model free rein over your account.
- **MCP servers and plugins are programs.** Installing one runs its code with your rights. Install only what you
  trust.
- **Downloaded models.** Model files from Hugging Face are loaded without running repository code
  (`trust_remote_code` is off), but GGUF and safetensors parsers are only as safe as the libraries that read them.

## Data

Everything stays in `~/.flintbox` (conversations, settings, knowledge bases, training runs). Provider API keys are kept
in `~/.flintbox/config.json` in plain text and are masked in the settings screens; protect that folder like any other
credential store. Flintbox sends data only to the model providers you configure and to the sites the tools fetch.
