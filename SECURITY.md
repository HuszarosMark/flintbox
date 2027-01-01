# Security

Flintbox is an agent: a language model decides which tools to call, and those tools read files, change files, run
PowerShell and fetch web pages on your machine, under your user account. This page says what stands between the
model and your machine, what does not, and how to report a problem.

## Reporting a vulnerability

Use GitHub's private vulnerability reporting on this repository (*Security › Report a vulnerability*). Please do not
open a public issue for a security problem. Include the Flintbox version, what an attacker controls (a web page, a file
in the working folder, a plugin marketplace, a model's output…) and the steps to reproduce.

**Supported versions:** the newest release. Security corrections are not made for older ones; see
[VERSIONING.md](VERSIONING.md#what-is-supported).

## What Flintbox protects against

The full description, the settings and a checklist for company use are in [docs/security.md](docs/security.md).

- **Prompt injection.** Text the agent reads (web pages, files, MCP results, knowledge bases) is cleaned
  (chat-template control tokens broken up, hidden Unicode removed), marked as untrusted data, and searched for
  injection signals. After a conversation has read outside content, commands, writes to files that run code, MCP tools
  that change things, saving memory or skills, and fetching unknown web addresses ask first, in every permission mode
  (guard level *strict*, the default).
- **Data leaving through a tool.** Web and MCP calls whose arguments contain a known key or something shaped like a
  key or token are refused. Reading credential files (SSH keys, `.env`, cloud credentials, browser profiles,
  Flintbox's own settings) always asks. Images in answers are shown as links and never loaded by themselves.
- **Other programs and users on the same computer.** The API needs an access token (`~/.flintbox/.api-token`,
  readable only by your account); each engine model's llama-server port has its own API key.
- **Web pages in your browser.** Every Flintbox program serves its interface and API on `127.0.0.1` only; other computers reach
  models only, and only after you switch on network sharing or Flintbox Serve. Requests
  whose `Host` is not `127.0.0.1` / `localhost` / `[::1]` are refused (DNS rebinding), and so are state-changing
  requests and WebSockets whose `Origin` is another site or another local port. CORS is opened only for VS Code
  webviews. Pages carry a strict Content-Security-Policy and may not be framed.
- **Path tricks in the API.** Request paths with `..`, `.` or backslash segments are refused; ids from the API never
  leave their folders.
- **A folder you open in VS Code.** The extension's settings that choose which program runs (`flintbox.serverCommand`,
  `flintbox.installPath`), which server is trusted (`flintbox.serverUrl`) and what Flintbox may do (`flintbox.permissionMode`,
  `flintbox.fileAccess`, `flintbox.webAccess`) are read from your user settings only; a folder's `.vscode/settings.json`
  cannot change them. The extension does not run in untrusted (Restricted Mode) workspaces.
- **Plugin marketplaces.** Names and paths in a marketplace file must be plain names inside the marketplace; git
  addresses must be `https://`, `ssh://` or `git@` and are passed after `--`.
- **Writes outside the working folder** are refused before any approval when file access is limited to the folder
  (the VS Code default). Paths are resolved first, so `..` and links do not get around it.
- **Settings at rest and accountability.** API keys in `config.json` are encrypted with Windows DPAPI. An audit log
  with a hash chain records tool calls, approvals, injection signals and settings changes. An administrator can fix
  settings for all users in `%ProgramData%\Flintbox\policy.json` (allowed modes, web access, model endpoints, MCP
  servers, plugins, downloads, mandatory audit).

## What it does not protect against

- **Commands are checked, not sandboxed.** In *Edit files freely* (and *Fully automatic* with *This folder only*) a command in a
  conversation that has read no outside content runs without asking if its text names no path outside the folder and
  matches no risky pattern (`flintbox/cmdcheck.py`). The check reads the command text only: a script it starts can do
  anything your account can. Use *Ask* mode to approve every command.
- **A steered model within its permissions.** The guard limits what an injection can make the agent *do*; it cannot
  stop a model from giving a wrong or misleading answer, or writing wrong code into an ordinary file. Injection signals
  are a warning light: a well-made injection may not trigger them.
- ***Fully automatic* with whole-computer access** and the guard on *standard* or *off* gives the model free rein over your account.
- **Programs running as you.** They can read your files, the token file and the DPAPI-protected keys.
- **MCP servers and plugins are programs.** Installing one runs its code with your rights. Install only what you
  trust. MCP tool descriptions are checked for injected instructions and marked, not removed.
- **Downloaded models.** Model files from Hugging Face are loaded without running repository code
  (`trust_remote_code` is off), but GGUF and safetensors parsers are only as safe as the libraries that read them.

## Data

Everything stays in `~/.flintbox` (conversations, settings, knowledge bases, training runs). Provider API keys in
`~/.flintbox/config.json` are encrypted with Windows DPAPI and masked in the settings screens; conversations and
knowledge bases are not encrypted by Flintbox (use disk encryption). Flintbox sends data only for what
you set up or start; the [README](README.md#privacy) lists the cases.
