# About this manual

<p class="lead">Flintbox is an agent for language models that run on your own computer. You describe a task in plain
language; the model reads your files, runs commands, searches the web and your documents, and changes what needs to be
changed – under rules that you set.</p>

This manual explains Flintbox step by step: how to connect a model, how to give the agent work, how to stay in
control of what it changes, and how to extend it with memory, skills and plugins. Every chapter has screenshots
from the program and worked examples.

Flintbox is one of four programs that are installed together:

| Program | What it is for | Manual |
|---|---|---|
| **Flintbox** | The agent: chat with a model that can work on your files and tools | this manual |
| **Flintbox RAG** | Knowledge bases from your documents and websites, and a research chat | *Flintbox RAG User Manual* |
| **Flintbox Data Prep** | Turning websites, documents and datasets into training data, cleaned by your local model | *Flintbox Data Prep User Manual* |
| **Flintbox Model Builder** | Adapting existing models to your data (QLoRA and more), building new small models, testing and inspecting them | *Flintbox Model Builder User Manual* |

The four programs share one data folder (`%USERPROFILE%\.flintbox`), one list of model connections and one list of
models. A knowledge base made in Flintbox RAG can be attached to any Flintbox conversation, and a model trained in
Flintbox Model Builder can be chosen in Flintbox's model picker. The *Programs* list at the bottom of the sidebar opens
the other programs.

!!! note "About the examples"
    The screenshots were taken with demonstration data: a small Python project called **pump-monitor** that reads
    the sensors of a water pumping station, and a scripted demo model. Your own folders, models and answers will
    differ. The model in the screenshots is called *qwen3-8b-instruct*; any model with tool calling works the same way.

**Conventions.** Buttons, menus and fields are written in **bold** or *italics* as they appear on screen. A path
through menus is written with ›, for example *Settings › Models*. Text you type is shown `like this`.

# Getting started

## Requirements

- Windows 10 or 11 (64-bit). The window uses Microsoft Edge WebView2, which is part of Windows 11.
- A language model that Flintbox can reach. This can be:
    - a local model server on this computer – Ollama, LM Studio, llama.cpp, vLLM, Jan, KoboldCpp and others;
    - a model server on another computer in your network;
    - a cloud service with an OpenAI-compatible API, such as OpenRouter, OpenAI, Mistral or DeepSeek;
    - Flintbox's own engine, which runs GGUF model files with llama.cpp (see *Settings › Engine*).
- For good results with tools: a model that supports **tool calling**, for example Qwen3, Qwen3-Coder, Qwen 3.5/3.6,
  Llama 3.1+ or Mistral Small. Models of about 7B parameters and up work well; smaller models can do simple tasks.

## Installing

1. Download `Flintbox-Setup-<version>.exe` from the project's GitHub *Releases* page.
2. Run it. No administrator rights are needed; Flintbox is installed into `%LOCALAPPDATA%\Programs\Flintbox`.
3. Choose a setup type. *Flintbox and Flintbox RAG only* is enough for this manual. *Everything* also installs the
    two training programs and downloads their training environment (about 6 GB).
4. Start **Flintbox** from the Start menu.

Upgrading works the same way: run the newer installer. Your conversations, settings and knowledge bases are kept.

## The main window

[[fig:core-welcome|The Flintbox window right after the first start. Left: navigation and conversations. Centre: the
conversation. Bottom: the input box with the permission mode and the model picker.]]

| Area | What you find there |
|---|---|
| **Sidebar** (left) | *New conversation* (<kbd>Ctrl</kbd>+<kbd>K</kbd>), *Extensions*, *Models*, the conversation search, your recent conversations, the other Flintbox programs, *Settings* and the light/dark theme switch |
| **Top bar** | The conversation's title (click to rename it), the **working folder**, the context-usage indicator, the *Self-check* switch and the button that opens the side panel |
| **Conversation** | Your messages, the agent's answers and every tool it used |
| **Input box** | Where you type. Below it: attach a file (📎), the **permission mode**, the **model** and the send button |
| **Side panel** (right, optional) | *Plan*, *Context*, *Files* and *Memory* of the current conversation |

## Your first conversation in five steps

1. **Connect a model.** If Flintbox finds a local model server, it is ready to use. Otherwise open *Settings ›
    Models › New connection* (see chapter *Model connections*).
2. **Choose the working folder.** Click the folder name in the top bar and pick the folder of your project. The agent
    works inside this folder: it reads files from it and writes files into it.
3. **Choose a permission mode.** Leave it on **Ask before changes** at first: every change then waits for your approval.
4. **Describe the task** in the input box and press <kbd>Enter</kbd> (<kbd>Shift</kbd>+<kbd>Enter</kbd> starts a new
    line). The suggestion cards on an empty conversation fill in typical first tasks.
5. **Watch and decide.** The agent shows each step. When it wants to change something, it asks.

# Working with the agent

## How the agent works

When you send a message, the agent runs a loop:

1. It reads your message together with the conversation so far, the working folder's project notes (`AGENTS.md`,
    `CLAUDE.md` and similar files, if present), its memory and the list of tools it may use.
2. It either answers, or calls one or more **tools** – read a file, search, run a command…
3. Flintbox runs each tool (after asking you, if the permission mode requires it) and gives the result back to the
    model.
4. This repeats until the model answers without calling a tool, or until the step limit (60 by default) is reached.

Each tool call appears in the conversation as a compact line with its name, its target and its duration. Click a line
to see the details: the exact arguments and the result the model received.

## Example 1 – Getting to know a project

The working folder is the pump-monitor project. We ask:

```
Give me an overview of this project
```

[[fig:core-overview|The agent lists the folder (*Folder*), reads the README (*Read*), thinks it over (*Reasoning*,
collapsed) and writes the overview.]]

What happened:

- **Folder** – the `list_dir` tool showed the files and folders of the project.
- **Read README.md** – the `read_file` tool read the README.
- **Reasoning** – models that think before answering (Qwen3, DeepSeek-R1 and others) show their reasoning in a separate,
  collapsible block. It is not sent back to the model in later turns.
- The **answer** is formatted text: tables, code blocks with a *copy* button, lists.

!!! tip "Ask follow-up questions"
    The conversation keeps its context. After an overview you can simply write `Where is the dry-run alarm
    handled?` or `Explain alarms.py`.

## Example 2 – Changing code, with approval

Next we ask the agent to make a change:

```
Yes, add input validation for the flow sensor
```

The agent makes a short **plan** (shown in the side panel), reads `pump/controller.py` and then wants to edit it.
Because the permission mode is *Ask before changes*, it stops and shows an **approval card**:

[[fig:core-approval-card|The approval card shows exactly what will change: removed lines in red, added lines in green.]]

| Button | Effect |
|---|---|
| **Allow** | This one change is made. |
| **Always, in this conversation** | This tool (here: editing files) no longer asks for the rest of the conversation. |
| **Deny** | The change is not made. Write a reason in *Message to the agent* – for example `Use a constant for the limit` – and the agent gets it as feedback and tries again. |

After *Allow* the agent finishes its plan and reports what it did:

[[fig:core-done|The finished task. The side panel's *Plan* tab shows every step ticked off.]]

## Undoing changes (rewind)

Before every file change Flintbox saves the previous content of the file. Next to each of your messages there is a
**↶ rewind** button. It restores every file that was changed after that message and removes the later part of the
conversation. Use it when a task went in the wrong direction: rewind, reword the request and send it again.

!!! warning "What rewind does not undo"
    Rewind restores files that Flintbox's own tools wrote or edited. Effects of commands – a package that was installed,
    a file that a script deleted, a commit that was pushed – are not undone.

## Attachments, images and slash commands

- **📎 Attach** a file or an image, or paste an image into the input box. Images need a model with vision support.
- **/** at the start of the input box opens the list of commands and skills. Choose one, or keep typing to filter it.
  Skills are described in the chapter *Memory, identity and skills*.

[[fig:core-composer|The input box: attachments, the permission mode, the model picker and the send button. While the
agent works, the send button turns into a stop button.]]

## The model picker

The menu at the bottom right lists every model of every connection. The choice is remembered per conversation, so
you can, for example, use a fast small model for quick questions and a larger one for complex work. The context
indicator in the top bar (for example *20% context*) shows how much of the model's context window the conversation
uses. When it fills up, Flintbox first shortens old tool results, then summarises the oldest part of the conversation;
the original messages stay visible and stored.

## Self-check (verification)

With the **Self-check** switch in the top bar on, every task that changed something is followed by an independent
**verifier**: a separate agent that did not do the work. It reads the changed files, runs the tests where it can, and
reports *PASS* or *FAIL*. On *FAIL* the main agent gets the report and fixes the problem, up to two rounds.

Self-check makes tasks slower but catches claims such as "all tests pass" that were never checked. Turn it on for
larger changes.

## Subagents

For larger tasks the agent can split the work and start **subagents**: separate agents, each with a fresh context, that
work on independent parts in parallel (two at a time by default). They appear as live cards under the message. There
are three roles:

| Role | May use | Used for |
|---|---|---|
| *worker* | every tool the permission mode allows | doing a self-contained piece of work |
| *explorer* | read-only tools | investigating and reporting back |
| *verifier* | read-only tools and commands | checking results, running tests |

You do not have to ask for subagents; the agent decides. You can encourage it: `Check these three modules in
parallel and report problems`.

# The agent's tools

The agent works only through tools. Knowing them tells you what it can do – and what an approval card is about to do.

| Tool | Class | What it does |
|---|---|---|
| `read_file` | read | Reads a text file with line numbers; long files in parts |
| `list_dir` | read | Shows a folder as a tree (two levels by default) |
| `glob` | read | Finds files by pattern, for example `**/*.py` |
| `grep` | read | Searches file contents with a regular expression (ripgrep, which ships with Flintbox) |
| `write_file` | write | Creates or overwrites a file with its full content |
| `edit_file` | write | Replaces one exact passage of a file; the passage must occur exactly once |
| `run_command` | exec | Runs a PowerShell command in the working folder, with a time limit; long-running ones in the background |
| `process_output` | read | Shows the output of a background command |
| `process_kill` | exec | Stops a background command |
| `web_search` | network | Searches the web |
| `web_fetch` | network | Reads a web page as text, in parts |
| `knowledge_search` | read | Searches the knowledge bases attached to the conversation |
| `memory` | meta | Adds, replaces or removes entries of USER.md and MEMORY.md |
| `skill_view` | meta | Loads the full instructions of a skill |
| `skill_manage` | meta | Creates or improves the agent's own skills |
| `session_search` | meta | Full-text search over all your past conversations |
| `session_notes` | meta | The conversation's living notes |
| `todo_write` | meta | The plan in the side panel |
| `ask_user` | meta | Asks you a question, optionally with choices |
| `tool_search` | meta | Loads plugin tools that were left out of the prompt to save context |
| `delegate_task` | meta | Starts subagents for independent parts of the work |
| `verify_work` | meta | Starts an independent verifier for the work done |

Plugin (MCP) tools come on top, for example GitHub's issue and pull request tools.

**Which classes ask for approval:**

| Class | Plan | Ask before changes | Edit files freely | Fully automatic |
|---|---|---|---|---|
| read, network, meta | runs | runs | runs | runs |
| write | not available | asks | runs inside the folder, asks outside | runs |
| exec, plugin tools | not available | asks | runs if it stays in the folder and is not risky | runs |

[[fig:core-approval|An approval card in the conversation: the agent waits until you decide. The side panel shows the plan
at the same time.]]

# Permission modes

The permission mode decides what the agent may do without asking you. Choose it in the menu next to the 📎 button;
it applies to the current conversation.

| Mode (as shown) | Reading, searching, web | Changing files | Commands and plugin tools |
|---|---|---|---|
| **Plan – read only** | allowed | not allowed – the agent writes a plan for your approval instead | not allowed |
| **Ask before changes** (default) | allowed | an approval card for each change | an approval card for each command |
| **Edit files freely** | allowed | allowed inside the working folder; outside it, an approval card | commands that stay inside the folder run; others ask |
| **Fully automatic** | allowed | allowed | allowed |

**Which commands run without asking** in *Edit files freely*: a command runs directly if it names no path outside the
working folder and is not risky. Risky means, for example, a recursive delete, installing or removing packages,
downloading, `git push` / `reset --hard` / `clean`, stopping processes, changing the registry or system settings, or
asking for administrator rights. Such commands always ask, and the approval card says why.

!!! warning "Choosing a mode"
    The check reads the command text; it protects against mistakes, not against a deliberately hostile model. Use
    *Fully automatic* only in a folder you can afford to lose, for example a fresh git checkout, and with a model
    you trust. Start new projects in *Ask before changes* or *Plan – read only*.

### Example: plan first, then build

1. Switch to **Plan – read only** and write: `Add a CSV export of the hourly flow values. Plan it first.`
2. The agent reads the code and presents a plan. Nothing is changed.
3. If the plan is good, switch to **Edit files freely** and write `Go ahead`.

# The side panel

The button at the right end of the top bar opens the side panel. Its four tabs belong to the current conversation.

## Plan

[[fig:core-panel-plan|The *Plan* tab. The agent keeps the plan current while it works; finished steps are ticked off.|48%]]

For tasks of three or more steps the agent writes a plan with the `todo_write` tool. One step is *in progress* at a
time. Watching the plan is the quickest way to see where the agent is.

## Context

[[fig:core-panel-context|The *Context* tab: persona, custom instructions, knowledge bases, reference files and living notes.|48%]]

| Field | What it does |
|---|---|
| **Persona** | A behaviour profile for this conversation, for example *Coder* or *Researcher* (see *Personas*). |
| **Instructions for this conversation** | Extra rules, for example `Answer in English. The project uses Python 3.12. Do not add dependencies.` |
| **Knowledge bases (RAG)** | Tick the knowledge bases the agent may search with `knowledge_search`. They are made in Flintbox RAG. |
| **Search automatically for every question** | On: the ticked knowledge bases are searched before every answer. Off: the agent searches only when it decides to. |
| **Reference files and folders** | Files the agent should base its answers on. |
| **Living notes** | Key facts and decisions that must survive when the conversation is summarised. The agent writes them too. |

Press **Save** after changing the fields.

### Example: answering from your documentation

1. In Flintbox RAG, create a knowledge base from the folder that holds the pumping station handbook.
2. In Flintbox, open the *Context* tab and tick **Pump station handbook**.
3. Ask: `According to the handbook, how often may a pump be restarted after a trip?` The agent searches the knowledge
    base and answers with the source, for example *at most 3 times per hour (02 Venting and restart.md)*.

## Files

[[fig:core-panel-files|The *Files* tab lists every file the agent changed in this conversation.|48%]]

Click a file to see its content. To undo the changes, use the ↶ rewind button next to your message.

## Memory

[[fig:core-panel-memory|The *Memory* tab: what the agent remembers about you and its own notes.|48%]]

See the next chapter.

# Long conversations and the context

Every model has a **context window**: the most text it can consider at once, for example 32,768 tokens. Everything
counts: the instructions, the tool list, the conversation and every tool result. Flintbox keeps a conversation inside
the window automatically:

| What | When | Effect |
|---|---|---|
| **Long tool results** | always | A result longer than 12,000 characters keeps its first 70 % and its last 30 %, with a note of what was left out |
| **Old tool results shortened** | the request would use more than 60 % of the budget | Tool results older than the last 8 messages are cut to their first 600 characters |
| **Summary** | the request would still not fit | Everything except the last 6 messages is summarised by the model; the summary replaces them in the prompt |
| **Plugin tools left out** | more than 12 plugin tools are enabled | Only their names are sent; the agent loads the ones it needs with `tool_search` |

The budget is the context length × 0.78, minus the room kept for the answer. The ring in the top bar shows how full
the context is. Summarised messages stay visible in the conversation and stored on disk; only the model sees the
summary.

**Living notes** survive the summary: facts, decisions and constraints in the side panel's *Context* tab are sent with
every request. The agent writes them itself for long tasks; you can add your own.

**Project files.** If the working folder contains `AGENTS.md`, `CLAUDE.md`, `.flintbox.md`, `FLINTBOX.md` or
`.cursorrules`, each is added to the prompt (up to 6,000 characters each). It is the best place for project rules:
how to run the tests, the code style, what not to touch.

!!! tip "Keeping long tasks on track"
    - Split large work into requests of one goal each.
    - Write the important constraints into the living notes or into `AGENTS.md`.
    - Start a new conversation for a new topic: a fresh context is faster and more accurate.

# Memory, identity and skills

Flintbox remembers things across conversations, in plain text files that you can read and edit.

| File | Content | Who writes it |
|---|---|---|
| **SOUL.md** | The agent's identity and working style, included in every conversation | you |
| **USER.md** | Facts about you: preferences, background, style | the agent (with the `memory` tool) and you |
| **MEMORY.md** | The agent's own notes: environment, projects, lessons learned | the agent and you |

All three are under *Settings › Identity and memory*; USER.md and MEMORY.md also in the side panel's *Memory* tab.
Entries are separated by a line with `§`. Both memory files have a size limit, so the agent keeps them short and
replaces old entries instead of piling up new ones.

[[fig:core-settings-soul|*Settings › Identity and memory*: SOUL.md, USER.md and MEMORY.md.]]

### Example: teaching the agent a preference

Write: `Remember that I always want metric units (m³/h and bar).` The agent stores it in USER.md with the `memory`
tool. In every later conversation it will use metric units without being told.

## Personas

[[fig:core-settings-personas|*Settings › Personas*. Each persona has an ID, a name, a short description and instructions.]]

A persona is a set of instructions for a kind of work. Flintbox comes with *Coder*, *Researcher* and *Orchestrator*;
you can change them and add your own with **New persona**. Choose the persona per conversation in the side panel's
*Context* tab.

## Skills

A **skill** is a written procedure: when to use it, and the steps. Skills live in `%USERPROFILE%\.flintbox\skills\<name>\SKILL.md`.

- The agent sees only the names and descriptions of the skills, and loads a skill's full text when a task matches.
- After a complex task (five or more steps) the agent may save what it learned as a new skill, or improve an existing one,
  with the `skill_manage` tool.
- Every skill is also a **/command**: type `/` in the input box and choose it.
- Skills from other tools in the same format (for example `%USERPROFILE%\.claude\skills`) are loaded too; set the folders
  under *Settings › Advanced › External skill folders*.

### Example: a release checklist

The demo data contains a skill called *release-checklist* with four steps (run the tests, bump the version, update the
changelog, tag and push). Typing `/release-checklist` runs it; asking `Prepare a release` lets the agent find and
load it by itself.

# Model connections

Open *Settings › Models*.

[[fig:core-settings-models|*Settings › Models*: the connections, the subagent model and the sampling settings.]]

Each connection is a server with an OpenAI-compatible API. For each one Flintbox shows the address, the models it
offers and the context length. **Use** makes a connection the active one, **Edit** changes it, the bin removes it.
*Import from Goose* copies the providers configured in the Goose agent.

Below the list:

| Field | Meaning |
|---|---|
| **Subagent model** | The connection and model that subagents use. Empty means the same model as the conversation. On a slower machine a smaller, faster model here speeds up large tasks. |
| **Temperature** | Randomness of the answers. 0.6 is a good default; lower is more predictable. |
| **Max. output tokens** | The longest answer the model may write in one step. |

## Adding a connection

Click **New connection**.

[[fig:core-connect-wizard|The connection wizard. Local servers that are running are listed at the top with their
models; below are the presets for the common servers and cloud services.]]

**A local server that Flintbox found.** Click **Add** next to it. Done.

**Another type.** Click its tile. The wizard fills in the usual address. Then:

1. Check the **address** (for a server on another computer, replace `127.0.0.1` with its IP address).
2. For cloud services, paste the **API key**. It is stored only in your local configuration file.
3. Press **Test**: the wizard fetches the model list, detects the context length when the server reports it, and can
    send a short test message and show the response time.
4. Choose the default model and press **Save**.

**Custom headers.** Some gateways need extra HTTP headers; add them under the advanced options of the wizard.

### Example: using a model on another computer

Your workstation runs `llama-server` with a larger model, listening on port 8080, at the address 192.168.1.40.

1. *New connection* › **llama.cpp server**.
2. Address: `http://192.168.1.40:8080/v1`.
3. **Test**, then **Save**. In the screenshot above this connection is called *Workstation (LAN)*.

!!! note "The server must accept connections from the network"
    `llama-server` listens only on the local computer by default. Start it with `--host 0.0.0.0` on the workstation,
    and allow the port in its firewall.

## Keys and web search

[[fig:core-settings-secrets|*Settings › Keys and web*: API keys and the web search engine.]]

| Key | Used for |
|---|---|
| `GITHUB_TOKEN` | the built-in GitHub plugin (MCP) |
| `BRAVE_API_KEY`, `TAVILY_API_KEY` | web search through Brave or Tavily |
| `HF_TOKEN` | downloading gated models from Hugging Face |

You can add your own keys with **Add** and refer to them in plugin settings as `${NAME}`. Keys are stored in
`%USERPROFILE%\.flintbox\config.json` on your computer only.

**Web search engine.** *auto* tries Tavily, Brave and SearXNG when they are configured, then a keyless search. Choose a
fixed engine if you prefer one.

## The Flintbox engine (llama.cpp)

[[fig:core-settings-engine|*Settings › Engine*: the llama.cpp runtime that was found, and the models of the engine.]]

Flintbox can run GGUF model files itself with llama.cpp's `llama-server`. It looks for the runtime automatically
(Ollama's CUDA build is preferred, then the Vulkan build that ships with Flintbox). Add a model with *Add a GGUF*: choose a
downloaded GGUF or enter the path of any `.gguf` file. Engine models start when they are first used and appear in the
model picker as *llama.cpp · …*. Models trained or built in Flintbox Model Builder are added from its *My
models* page.

## Advanced settings

[[fig:core-settings-advanced|*Settings › Advanced*: limits that suit local models.]]

| Setting | Default | Meaning |
|---|---|---|
| Max. steps per request | 60 | Tool-call rounds before the agent must stop |
| Parallel subagents | 2 | Subagents running at the same time. Use 1 with a single-slot server. |
| Self-check rounds | 2 | Fix-and-verify rounds after a failed self-check |
| Load MCP tools on demand above this count | 12 | Above this many plugin tools, only their names are sent; the agent loads the ones it needs. This saves context on small models. |
| Tool output limit | 12000 | Characters of a tool result passed to the model; the middle of longer results is left out |
| Compact at this fraction of the context | 0.78 | When the conversation is summarised |
| Default permission mode | Ask | The mode of new conversations |

# Choosing a local model for Flintbox

The agent asks a lot of a model: it must follow instructions, call tools correctly and keep a plan over many steps.

| What matters | Why | Recommendation |
|---|---|---|
| **Native tool calling** | Correct tool calls on the first try | Qwen3, Qwen3.5/3.6, Qwen3-Coder, recent Llama, Mistral and Gemma models. llama.cpp needs `--jinja` |
| **Context** | Tool results fill the context fast | at least 16k tokens, 32k recommended |
| **Size** | Planning over many steps | 7–8B for small tasks; 14B and up, or a mixture-of-experts model such as Qwen3-Coder-30B-A3B, for real coding work |
| **Server slots** | Subagents run in parallel | with a single slot (`-np 1`), set *Parallel subagents* to 1 |

Models that write tool calls as text (the Hermes `<tool_call>` format) still work: Flintbox reads them from the text.
Reasoning models show their thinking in a separate block, which is never sent back to the model.

A practical setup on a 6–8 GB GPU: a 4–8B model with tool calling for the main conversation, the same or a smaller one
as the *Subagent model*, self-check on for larger changes.

# Extensions and plugins

Open **Extensions** in the sidebar.

[[fig:core-extensions|The Extensions page: plugins, skills and connectors from the marketplaces, and everything that is installed.]]

| Tab | Content |
|---|---|
| **Plugins** | Plugins from the Claude plugin marketplaces. A plugin can bring skills, `/commands`, agent roles and MCP servers. |
| **Skills** | Single skills, for example from Anthropic's skills collection. |
| **Connectors** | MCP servers from the MCP registry: GitHub, databases, issue trackers, browsers and more. |
| **Installed** | What you installed, with switches to turn each item on or off. |

Install with one click; the new skills, commands and tools work at once, without a restart.

**MCP servers** connect the agent to other programs and services. Flintbox supports local servers (stdio, started with
`npx` or `uvx` – both ship with Flintbox) and remote servers (streamable HTTP and SSE). The configuration uses the same
`mcpServers` format as Claude Desktop, and *Import* copies servers from Claude Desktop, Claude Code, Cursor, VS Code and
Goose.

### Example: connecting GitHub

1. Create a personal access token on GitHub.
2. *Settings › Keys and web*: paste it as `GITHUB_TOKEN` and save.
3. *Extensions › Installed*: turn on **github**.
4. Ask: `List the open issues of my pump-monitor repository and suggest which to fix first.`

!!! warning "Plugins run with your rights"
    A local MCP server is a program running on your computer. Install plugins only from sources you trust. Plugin tools
    always ask for approval in *Ask before changes* and *Edit files freely*.

# Models page (Hugging Face)

Open **Models** in the sidebar to find and download open models.

[[fig:core-hub|The Models page, searching for Qwen3 models sorted by downloads.]]

- The top line shows your GPU and memory, whether Ollama is running, and whether a Hugging Face token is set.
- **Search** by name, and filter by **parameters**, **format** (GGUF or original safetensors), **quantization** and
  **file size**.
- Each model shows its size, format and a badge that compares it with your hardware: **GPU** (fits in video memory),
  **GPU+RAM** (runs, partly in system memory, slower) or **too large**.
- Open a model to see its files. Download a GGUF into Ollama (`ollama pull`) or as a file for the Flintbox engine.

### Example: choosing a model for a 6 GB GPU

Filter *Parameters* to **7–9B** and *Format* to **GGUF**. Pick a model with the **GPU+RAM** badge and the *Q4_K_M*
quantization, or a **4B** model with the **GPU** badge if speed matters more than quality.

# More worked examples

## Example 3 – Finding and fixing a failing test

1. Working folder: the project. Mode: **Ask before changes**. Self-check on.
2. Ask: `Run the tests. If any fail, find the cause and fix it.`
3. The agent runs `uv run pytest` (an approval card for the command), reads the failure, opens the code with
    `read_file`, and proposes a fix as an `edit_file` card with the diff.
4. After *Allow* it runs the tests again. The verifier then checks independently that the tests really pass.

If the fix touches the wrong place, **Deny** with a note – `The test is right, the function is wrong` – and the agent
tries again with your hint.

## Example 4 – Research with the web

1. Mode: **Plan – read only** (nothing will be changed). Web search needs no setup.
2. Ask: `Which Python libraries can read Modbus TCP registers? Compare the two most used ones, with their licence and
    last release.`
3. The agent searches, reads the projects' pages with `web_fetch`, and answers with a table and the addresses it used.

For better results, add a search API key (Tavily or Brave) under *Settings › Keys and web*.

## Example 5 – Reviewing a project with subagents

1. Ask: `Review the modules in pump/ for error handling. Check each module in parallel and give me one list of problems,
    ordered by severity.`
2. The agent starts *explorer* subagents, one per module; they appear as live cards under the message and work at the
    same time (two by default).
3. Each reports back; the agent merges the reports into one list.

Subagents keep the main conversation's context small: each reads its own files and returns only its findings.

## Example 6 – Working with a skill

1. Ask: `When I say "prepare a release", run the tests, bump the patch version in pyproject.toml, add the changes to
    CHANGELOG.md and tag the commit. Save this as a skill.`
2. The agent writes `skills\prepare-release\SKILL.md` with `skill_manage`.
3. Next time, type `/prepare-release` – or just write `prepare a release` – and it follows the saved steps.

[[fig:core-slash|Typing `/` lists the commands and skills; keep typing to filter.]]

# Security and privacy

- **Your data stays local.** Conversations, memory, skills and settings are in `%USERPROFILE%\.flintbox`. Flintbox has
  no telemetry and no update check.
- **What goes where.** Your messages, the files the agent reads and the tool results go to the model you chose. With a
  local model they stay on your computer; with a cloud model they go to that service. Web searches go to the search
  engine.
- **Keys** are stored in `config.json` in your profile, and are passed to plugins only through the `${NAME}` references
  you write.
- **Commands run as you.** The agent's commands have your rights. The permission mode is your protection: start in
  *Ask before changes*, and use *Fully automatic* only in a folder you can afford to lose.
- **Web pages are data.** A page the agent reads may contain text written to manipulate AI agents. Approval cards stop
  such a page from changing anything without you seeing it first.

# Frequently asked questions

**Which model should I start with?**
A model with native tool calling and a 32k context, as large as your GPU runs comfortably – see *Choosing a local
model*. The connection wizard finds running local servers by itself.

**The agent stops in the middle of a task.**
It reached the step limit (*Max. steps per request*, 60 by default), or the model ended its turn. Write `continue`, or
raise the limit in *Settings › Advanced*.

**Can I use two models in one conversation?**
Yes: change the model in the picker at any time; the conversation continues with the new one. Subagents can use a
separate model (*Settings › Models › Subagent model*).

**How do I make the agent forget something?**
Open *Settings › Identity and memory* or the side panel's *Memory* tab and delete the entry, or ask the agent to remove
it.

**Can the agent change files outside the working folder?**
In *Ask before changes* only after your approval; in *Edit files freely* it asks for anything outside the folder; in
*Fully automatic* it can.

**Does rewind undo commands?**
No – only the files Flintbox's own tools wrote. Use git for anything a command changed.

# Troubleshooting

| Symptom | Cause and solution |
|---|---|
| *The model does not answer* or *Connection refused* | The model server is not running, or the address is wrong. Start the server; check the connection with *Settings › Models › Edit › Test*. |
| The agent writes `<tool_call>` text instead of using tools | The model does not support native tool calls. Flintbox reads Hermes/Qwen-style tool text as a fallback; if that fails too, use a model with tool calling. |
| Answers stop in the middle | *Max. output tokens* is too low, or the context is full. Raise the limit, or start a new conversation. |
| The agent repeats the same step | Small models sometimes loop. Stop it, rewind, and describe the task in smaller steps. A larger model helps most. |
| Everything is slow with subagents | A single-slot server processes one request at a time. Set *Parallel subagents* to 1. |
| Too many approval cards | Use *Always, in this conversation* for tools you trust, or switch to *Edit files freely*. |
| Plugin tools are missing | Check *Extensions › Installed* – the server must be on. Missing keys (`${GITHUB_TOKEN}`) are set in *Settings › Keys and web*. |

Logs are in `%USERPROFILE%\.flintbox\logs`. For bugs, open an issue on the project's GitHub page; for security problems,
use GitHub's private vulnerability reporting.

# Glossary

| Term | Meaning |
|---|---|
| **Agent** | A language model that works in a loop: it calls tools, reads their results and continues until the task is done. |
| **Context window** | How much text a model can take into account at once, measured in tokens. |
| **GGUF** | The file format of llama.cpp and Ollama for (usually quantized) models. |
| **MCP** | Model Context Protocol: a standard way to connect tools and data sources to an agent. |
| **Permission mode** | The rule for what the agent may do without asking you. |
| **Quantization** | Storing a model's weights with fewer bits (for example 4 instead of 16) so it needs less memory. |
| **Skill** | A written procedure the agent can load and follow. |
| **Subagent** | A separate agent started by the main agent for a part of the work. |
| **Token** | The unit models read and write, about ¾ of an English word. |
| **Tool call** | A request from the model to run one of Flintbox's tools, such as `read_file` or `run_command`. |
