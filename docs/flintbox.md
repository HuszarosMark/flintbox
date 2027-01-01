# Flintbox — the agent

Flintbox is an agent for local and open-weight models. It drives any OpenAI-compatible chat endpoint through a tool loop:
- It reads and edits files, runs commands, searches the web and your knowledge bases.
- It delegates work to subagents and checks its own results.
- It does all this under a permission mode you choose.

- [Model connections](#model-connections)
- [The agent loop](#the-agent-loop)
- [Tools](#tools)
- [Permission modes](#permission-modes)
- [Checkpoints and rewind](#checkpoints-and-rewind)
- [Context management](#context-management)
- [Memory, identity and skills](#memory-identity-and-skills)
- [Incognito chat](#incognito-chat)
- [Performance bar](#performance-bar)
- [Subagents and verification](#subagents-and-verification)
- [Session context](#session-context)
- [MCP plugins and extensions](#mcp-plugins-and-extensions)
- [Recommendations for local models](#recommendations-for-local-models)

## Model connections

*Settings › Models* lists everything a conversation can run on: models that Flintbox runs itself (marked *llama.cpp* or
*PolyStrata*, with start, stop, settings and log), other servers and cloud services. **New connection** opens a wizard:

- **Local discovery.** It probes the default ports of these servers and lists the ones that answer:
  - Ollama
  - LM Studio
  - llama.cpp server
  - vLLM
  - Jan
  - KoboldCpp
  - text-generation-webui
  - LocalAI
- **Cloud presets:**
  - OpenRouter
  - OpenAI
  - Anthropic
  - Google Gemini
  - Groq
  - Mistral
  - DeepSeek
  - Together AI
- **Flintbox on another computer:** the address and key from *Settings › Network sharing* there (see below).
- **Custom:** any OpenAI-compatible base URL, with optional custom HTTP headers.

For every connection the wizard does three things:
- fetches the model list;
- detects the context length, where the server reports it;
- can send a test message and show its latency.

A separate **subagent model** can be set (Settings › Models). For example, a small fast model can do exploration
while a large one does the main work.

### Network sharing

Settings › *Network sharing* offers this computer's models to others on the local network, whichever program runs them,
at one OpenAI-compatible address: `http://<this computer's IP>:<port>/v1` (port 7850 unless you change it).

1. On the computer with the models: switch it on, and copy the address and the API key.
2. On the other computer: *New model connection › Flintbox on another computer*, enter both, *Connect and fetch models*.

- **What is shared.** Every connection to a server on this computer, engine models included; an engine model starts with
  the first request and stops when idle, as usual. Cloud connections can be chosen too, but others then use your key.
  The active model is listed first. Two connections with the same model name: the second is `name@connection`, also while the program of the first is closed.
- **Endpoints.** `GET /v1/models`, `POST /v1/chat/completions`, `/v1/completions` and `/v1/embeddings`, streaming
  included. Any OpenAI-compatible program can use them.
- **Limits.** The Flintbox window runs it, so it stops when you close Flintbox (the VS Code extension alone does not share),
  and the computer must stay awake. Requests from several computers queue unless the model server has several slots.
- **The address can change** when the router gives out a new one: reserve it there for a permanent setup.

For a dedicated server, or for many users, there is [Flintbox Serve](serve.md): the same sharing with keys per person, limits,
HTTPS and more. While it runs on this computer, it does the sharing instead of the Flintbox window.

What protects it is described in [Security](security.md#network-sharing).

**Tool calling.** Flintbox uses native OpenAI tool calls when the server supports them. When a model writes tool calls as
text instead, a fallback parser reads Hermes/Qwen `<tool_call>{…}</tool_call>` blocks and `<function=…>` blocks.
Reasoning (`reasoning_content`, or `<think>` blocks) is shown on a separate, collapsible channel.
Models that run in Flintbox's own engine (llama.cpp or PolyStrata) also get it back with the next request: templates such as those
of Qwen 4 and Nemotron expect it, and without it these models soon stop thinking. When the context fills up, older reasoning is
shortened first. It is never sent to other servers or online services, not even when you change the model in the middle of a
conversation. In an incognito conversation it is kept in memory only, like the rest of the conversation.

## The agent loop

Each user turn runs this loop:

1. The prompt is assembled: identity (`SOUL.md`), memory, the persona, project instructions, tool schemas, the
   session context.
2. The model answers. If it calls tools, each call is checked against the permission mode, executed, and the result
   is appended.
3. This repeats until the model answers without tool calls, or until `max_iterations` (default **60**) is reached.

A model that goes in circles is stopped earlier: when the same call with the same arguments has brought the same result three
times, the result says so; at the sixth time the turn ends (at the twentieth for calls that take 8 seconds or longer, such as
waiting for a download). A new call that changes something, for example an edit between two test runs, starts the count again.

Tool results longer than `tool_output_limit` (default **12 000** characters) keep their first 70 % and last 30 %, with
a note of how many characters were left out in between.

## Tools

| Tool | Risk class | Purpose |
|---|---|---|
| `read_file` | read | Read a text file with line numbers; offset/limit for large files |
| `write_file` | write | Create or overwrite a file |
| `edit_file` | write | Replace an exact snippet that must occur exactly once |
| `list_dir` | read | Directory tree (default depth 2) |
| `glob` | read | Find files by pattern |
| `grep` | read | Regex search over file contents (with the bundled ripgrep) |
| `run_command` | exec | PowerShell (Windows) or bash, with timeout; `background=true` for long-running processes |
| `process_output` | read | Status and recent output of background processes |
| `process_kill` | exec | Stop a background process |
| `web_search` | network | Web search, see below |
| `web_fetch` | network | Fetch a URL as readable text, with paging |
| `knowledge_search` | read | Hybrid search over the attached knowledge bases ([Flintbox RAG](rag.md)) |
| `memory` | meta | Add, replace or remove persistent memory entries (target `user` or `memory`) |
| `skill_view` | meta | Load a skill's instructions or one of its files |
| `skill_manage` | meta | Create or improve the agent's own skills |
| `session_search` | meta | Full-text search over all past conversations |
| `todo_write` | meta | The task plan shown in the right panel |
| `session_notes` | meta | Living notes of the session; they survive compaction |
| `ask_user` | meta | A clarifying question, optionally with choices |
| `tool_search` | meta | Load deferred MCP tools by keyword or by name |
| `mcp_tool_help` | read | Read the rest of an MCP tool's description when it was too long to send in full (over 5000 characters) |
| `delegate_task` | meta | Run independent subtasks in parallel subagents |
| `verify_work` | meta | Spawn an independent verifier for the work done |

**Web search engines**, in the order tried in `auto` mode:
1. Tavily, if `TAVILY_API_KEY` is set;
2. Brave, if `BRAVE_API_KEY` is set;
3. SearXNG, if `web.searxng_url` is set;
4. DuckDuckGo through the `ddgs` library (no key);
5. a keyless last-resort fallback.

`web.engine` can pin one engine.

## Permission modes

| Mode | Read, web and meta tools | File edits | Commands and MCP tools |
|---|---|---|---|
| **Plan** | yes | no: the agent presents a plan for approval | no |
| **Ask before changes** (default) | yes | approval card with a diff preview | approval card |
| **Edit files freely** | yes | allowed inside the working folder; outside it, approval card | commands that stay in the folder run; others and MCP tools ask |
| **Fully automatic** | yes | yes | yes |

Read tools, the web tools (`web_search`, `web_fetch`) and meta tools (memory, plan, skills…) never need approval. An
approval card offers *Allow*, *Always* (that tool, for the rest of the session; for commands only those that stay in the folder and are not risky) and *Reject*. You can write a
note on a rejection, and the agent gets it as feedback. Subagents ask through the same cards.
The mode can be changed while the agent works: it applies from the next action on, and cards that are already waiting
close by themselves if the new mode allows their action. Cards of the prompt-injection guard (below) stay.

**Which commands run without asking.** In *Edit files freely* (and *Fully automatic* with `file_scope` `workspace`), a command runs without asking if it stays in the folder: it names no path outside it (absolute, `..`, `~`, `$env:`/`%VAR%`) and is not risky (recursive delete, package install or removal, download, `git push`/`reset --hard`/`clean`, stopping processes, registry, system or environment settings, administrator rights). Other commands ask, and the card says why. *Always* on a command card does the same in Ask mode; risky commands still ask. The check reads the command text only, so it is a guard against mistakes, not a sandbox.

Commands do not get the environment variables that hold keys, tokens or passwords ([exceptions](configuration.md): `security.command_env`).

Two per-chat settings narrow these modes. The VS Code extension sets them, and the API accepts them as session meta:

- **File access** (`file_scope`). With `workspace`, a file write or edit outside the working folder is refused
  before any approval card, in every mode. In *Fully automatic*, MCP tools ask, and commands are checked as in *Edit files freely*. `machine` (the default) applies the table as it stands.
- **Web access** (`web`). With `false`, the web tools are removed from the model's tool list.

**The prompt-injection guard comes before the mode.** Once a conversation has read a web page, search results or an
MCP result (or a file with text aimed at an AI), commands, writes to files that run code, MCP tools that change
things, saving memory or skills and unknown web addresses ask first, in every mode (guard level *strict*; *standard*
leaves *Fully automatic* alone, *off* switches the guard off; choose in the menu next to the permission mode or in
*Settings › Advanced*; the level is one setting for all conversations). Credential files and writes to files that run by themselves (git hooks, editor tasks, shell profiles…) ask in every conversation, and web or MCP calls carrying a key are refused. The approval card
says *Flintbox guard* and why. Details: [Security](security.md#prompt-injection-guard). An organization policy can
also limit the modes and the guard level: see [Security › Organization policy](security.md#organization-policy).

## Checkpoints and rewind

Before every file change, Flintbox stores the file's previous content in `flintbox.db`. The ↶ button next to any of your
messages restores every file changed after that message and truncates the conversation to that point.

## Context management

- The real token usage reported by the server is shown as a ring in the header.
- When a request would exceed 60 % of its budget, old tool outputs (all but about the last 8 to 13 messages) are cut to their
  first 600 characters. The limit moves in steps of six messages, because a local model reads everything after a change again. The budget is `context_length × compact_at − max_tokens`, with `compact_at` = 0.78 by default.
- When it would still exceed the full budget, everything except the last 6 messages, or fewer when these are long, is **summarised by the model**.
  Your current request is kept word for word.
  The summary replaces them; the original messages stay in the database and in the UI.
- **Lazy tool loading:** when the enabled MCP tools exceed `deferred_tools_threshold` (default **12**), their schemas
  are left out of the prompt. The agent sees their names and loads what it needs with `tool_search`. On a 32k-context
  model this is the difference between a usable and a full context.

## Memory, identity and skills

| File | Purpose |
|---|---|
| `~/.flintbox/SOUL.md` | The agent's identity and working style, in every prompt |
| `~/.flintbox/memory/USER.md` | Facts about you that the agent should remember (size-limited) |
| `~/.flintbox/memory/MEMORY.md` | The agent's own notes across sessions (size-limited) |
| `~/.flintbox/skills/<name>/SKILL.md` | Skills: procedures the agent wrote or improved itself |
| `~/.claude/skills/` | Also loaded: skills in the same format from other tools (`skill_dirs`) |
| `~/.flintbox/personas/*.md` | Personas (Coder, Researcher, Orchestrator, or your own), chosen per session |

Skills are listed in the prompt by name and description only. The agent loads the full instructions with
`skill_view` when a task matches. Every skill is also a `/command` in the input box (`$ARGUMENTS`, `$1`…
substitution).

## Incognito chat

*Incognito chat* (`Ctrl+Shift+N`) starts a conversation that is kept in memory only and is gone after *End and forget* or
when Flintbox is closed. Memory, skills and MCP servers are switched off in it. What is covered and what is not:
[Security](security.md#incognito-conversations). `POST /api/sessions` with `"incognito": true` does the same.

## Performance bar

The bar above the chat shows the writing speed, graphics memory (with load and temperature, NVIDIA cards), main memory
with its speed, and processor load. While the model writes, the speed is estimated from the text (`~`); at the end the
exact figure replaces it. Reading the conversation is not counted. The button at the top right hides the bar, as does
*Settings › Advanced*; then nothing is measured. The readings come from `GET /api/perf` (`perf.py`).

## Subagents and verification

`delegate_task` runs independent subtasks in parallel, each with a fresh context. At most
`max_parallel_subagents` (default **2**) run at once. Each subagent has a role:

| Role | Tools | Use |
|---|---|---|
| `worker` | all tools allowed by the permission mode | Complete a self-contained piece of work |
| `explorer` | read-only tools | Investigate and report |
| `verifier` | read-only tools and commands | Check claims against the actual files, run tests, report PASS/FAIL |

Subagents appear as live cards under the message. Agents defined by plugins become additional roles.

**Verify switch.** When it is on, every task that changed something is followed by an independent, skeptical
verifier. On FAIL the main agent gets the report and fixes the problem, for up to `verify_rounds` rounds (default
**2**). The same check is available to the model as the `verify_work` tool.

## Session context

Per session you can set:
- the working folder;
- the persona;
- custom instructions;
- source files and folders the agent should base its answers on;
- attached knowledge bases.

From the working folder, each of these files that exists is added to the prompt automatically, up to 6000
characters each: `AGENTS.md`, `CLAUDE.md`, `.flintbox.md`, `FLINTBOX.md`, `.cursorrules`.

## MCP plugins and extensions

- **Transports:** stdio, streamable HTTP, SSE. The configuration uses the Claude Desktop `mcpServers` format and lives
  in `config.json`.
- **Import** from Claude Desktop, Claude Code, Cursor, VS Code and Goose in one click. Goose providers are imported
  automatically on first start.
- **From the MCP registry** (*Connectors*, search, **Add**): remote servers, npm and PyPI packages, and `.mcpb` bundles
  (the Claude Desktop extension format). A bundle is checked against the registry's SHA-256 and unpacked into
  `~/.flintbox/connectors`; deleting the connector deletes it. Its settings appear in *Settings › Keys and web* as
  `MCP_<CONNECTOR>_<SETTING>`; an empty one uses the bundle's default.
- **Programs on this computer,** for example Autodesk Fusion: switch on *Preferences › General › API › Fusion MCP Server*
  in Fusion, then add `fusion-local-mcp` from the registry. Flintbox connects to Fusion directly, without Autodesk's
  bridge bundle. With another port, paste `{"fusion": {"type": "http", "url": "http://127.0.0.1:27182/mcp"}}` with
  that port under *Add manually*. The program may
  be closed, opened again or started later; Flintbox connects it before the next request.
- **Blender:** search for `blender` and add `org.blender.lab/blender`, the Blender project's own server. It is not part of
  Flintbox: it is downloaded from Blender's site when you add it, always the same version, checked against its SHA-256. In Blender 5.1 or newer add the
  repository `https://lab.blender.org/` under *Preferences › Get Extensions*, install **MCP** and keep Blender open. The
  model can then run Python in Blender with your rights, so save your work first. The other results are not from Blender.
- **Servers with a sign-in** (OAuth), for example Runpod's `{"runpod": {"type": "http", "url": "https://mcp.runpod.io/"}}`: the
  connector shows *sign-in needed* and **Sign in**, which opens the service's page in your browser. Flintbox never opens it by
  itself. When the service lets a sign-in run out, press it again. *Sign out* deletes the sign-in from this computer; the
  permission itself is taken back on the service's page. A service that does not let programs register needs a key in an
  `Authorization` header instead. Details: [Security](security.md#connectors-and-money).
- **Pictures** in tool results (PNG, JPEG, WebP, GIF; up to 4 per result, 5 MB each) go to models that read images, the
  newest three of a conversation. llama-server, PolyStrata and Ollama say whether the model does; with other servers
  Flintbox tries once. A model of the Flintbox engine needs its `mmproj` file for this, see [Flintbox engine](engine.md#adding-a-model).
- **Built in:** GitHub's official remote MCP server. Set `GITHUB_TOKEN` under *Settings › Keys and web*. The
  `X-MCP-Toolsets` header narrows the tool set; the default is `repos,issues,pull_requests,actions,users`.
- **Extensions browser:** these sources, with one-click install:
  - the official Claude plugin marketplace (`anthropics/claude-plugins-official`);
  - Anthropic's skills (`anthropics/skills`);
  - the MCP registry;
  - your own marketplaces (`marketplaces` in the config).

  When a plugin is installed, its parts go live at once: skills, `/commands`, agents (as `delegate_task` roles) and
  `.mcp.json` servers. Plugin hooks are not supported. To write one, see [Writing a plugin](plugins.md).

## Recommendations for local models

- With a 32k context, keep lazy tool loading on and enable only the MCP servers a task needs.
- On a single-slot server (llama.cpp with `-np 1`), set parallel subagents to 1, or give subagents their own server.
- Coding work: Qwen3-Coder or a recent Qwen3.5/3.6 model with native tool calling. Hermes-format models work through
  the fallback parser.
- Node.js (`npx`) and uv (`uvx`) for stdio MCP servers ship with Flintbox; no separate installation is needed.
