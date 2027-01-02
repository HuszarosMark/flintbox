# Configuration

All five programs share `~/.flintbox/config.json` (or `$FLINTBOX_HOME/config.json`). Everything in it can be set from the
Settings views; this page is the reference for editing it directly. Flintbox re-reads the file when its modification
time changes. Keys you leave out take their default values.

## Reference

| Key | Default | Meaning |
|---|---|---|
| `providers[]` | `local` (`http://127.0.0.1:8080/v1`), `ollama` (`http://127.0.0.1:11434/v1`) | Model connections: `id`, `name`, `base_url`, `api_key` (encrypted on disk on Windows), `models[]`, `context_length`, optional `headers{}` |
| `active.provider` / `active.model` | `local` / `""` | The chat model |
| `subagent.provider` / `subagent.model` | `""` | Model for subagents; empty means the chat model |
| `permission_mode` | `ask` | `plan` (*Plan*), `ask` (*Ask before changes*), `auto_edit` (*Edit files freely*), `yolo` (*Fully automatic*) |
| `thinking` | `auto` | Whether the chat model thinks before it answers, for conversations without a choice of their own: `auto` (the model's own template decides), `on`, `off` |
| `temperature` | 0.6 | Sampling temperature for the agent |
| `max_tokens` | 4096 | Maximum answer length per model call |
| `max_iterations` | 60 | Tool-loop limit per turn; a model that repeats the same call without a new result is stopped earlier |
| `auto_verify` | false | The *Verify* switch |
| `verify_rounds` | 2 | Fix-and-verify rounds after a FAIL |
| `max_parallel_subagents` | 2 | Subagents running at once, at least 1 |
| `deferred_tools_threshold` | 12 | Above this number of MCP tools, schemas are loaded on demand |
| `tool_output_limit` | 12000 | Characters of a tool result passed to the model |
| `compact_at` | 0.78 | Fraction of the context window that triggers trimming and compaction |
| `default_workspace` | your home folder | Working folder for new sessions |
| `secrets{}` | `GITHUB_TOKEN`, `BRAVE_API_KEY`, `TAVILY_API_KEY`, `HF_TOKEN` | Referenced as `${NAME}` in headers and MCP configurations |
| `rag.k` | 8 | Excerpts returned per knowledge search |
| `rag.max_chars` | 9000 | Characters of excerpts passed to the model |
| `rag.check` | `true` | Let a model that Flintbox runs compare its answer with the excerpts, or with the web pages it is from. See [Flintbox RAG](rag.md#checking-the-answer) |
| `rag.rerank` | `true` | Sort the first results again with the ranking model, once it is downloaded. See [Flintbox RAG](rag.md#ranking-model) |
| `web.engine` | `auto` | `auto`, `tavily`, `brave`, `searxng`, `duckduckgo` |
| `web.searxng_url` | `""` | Your SearXNG instance |
| `skill_dirs[]` | `~/.claude/skills` | Extra folders scanned for skills |
| `marketplaces[]` | `anthropics/claude-plugins-official`, `anthropics/skills` | Plugin and skill marketplaces (`name`, `repo`) |
| `plugins{}` | `{}` | Installed plugins and their enabled state |
| `mcpServers{}` | GitHub (remote, built in) | MCP servers in the Claude Desktop format: `command` / `args` / `env` for stdio, `type` + `url` + `headers` for HTTP/SSE, `enabled` |
| `engine.llama_dir` | `""` | llama.cpp folder for the Flintbox engine; empty means automatic discovery |
| `engine.vram_reserve_mib` | automatic | VRAM the memory plan leaves free: 512 MiB on a card that drives a display, else 256 |
| `engine.ram_keep_gib` | 4 | RAM the memory plan leaves for your own programs |
| `engine.idle_unload_min` | 20 | Stop an engine model after this many idle minutes (0 = never) |
| `engine.evict` | true | Stop idle Flintbox engine models when a new one needs their VRAM |
| `engine.moe_cache` | true | Use left-over VRAM as a cache for MoE experts kept in RAM (CUDA llama-server with `--moe-cache-mib`) |
| `engine.mtp` | true | Draft with the model's own multi-token-prediction layer when it has one and the expert cache is in use (CUDA) |
| `engines[]` | `[]` | Flintbox engine models: `id`, `name`, `gguf`, `port`, `key` (API key, encrypted on disk), `mem` (`auto` / `manual`), `ctx`, `kv` (`auto`, `f16`, `q8_0`, `q4_0`), `ncmoe`, `ngl`, `idle_min`, `parallel` (requests at once), `loras[]` (`path`, `scale`), `draft`, `extra`; each also appears as a provider with `engine` set to its id |
| `share.enabled` | false | Offer this computer's models on the local network (*Settings › Network sharing*) |
| `share.port` | 7850 | Its port; the address is `http://<this computer>:<port>/v1` |
| `share.key` / `share.require_key` | made on first use / true | The API key other computers need (encrypted on disk) |
| `share.providers` | `null` | Ids of the shared connections; `null` means every connection to a server on this computer |
| `perf_bar` | true | The performance bar above the chat; `false`: hidden, and nothing is measured |
| `serve.*` | | Flintbox Serve: keys (hashes only), names, networks, limits, encryption. Change it on its pages; see [Flintbox Serve](serve.md) |
| `providers[].cert` | `""` | The certificate (PEM) you confirmed for an HTTPS server; the connection accepts only this one |
| `security.injection_guard` | `strict` | Prompt-injection guard: `strict` (guarded actions ask in every mode), `standard` (not in *Fully automatic*), `off`. Also in *Settings › Advanced*. See [Security](security.md) |
| `security.command_env` | `[]` | Names of environment variables with keys that the agent's commands may see, for example `["GITHUB_TOKEN"]`. Without it, variables that hold keys, tokens or passwords are not passed to commands |
| `security.require_token` | true | The local API needs the access token |
| `security.audit` | true | Keep the audit log in `logs/audit` |
| `security.protect_secrets` | true | Encrypt API keys and tokens in this file with Windows DPAPI |
| `train.output_dir` | `""` | Default output folder for trainings and builds; empty means `~/.flintbox/train/jobs` |
| `train.backend` | `"windows"` | Where Model Builder trains: `windows` (`~/.flintbox/train-env`) or `wsl` (an environment inside WSL 2) |
| `train.wsl_distro` | `""` | The WSL distribution for `wsl`; empty means the first one `wsl -l` lists |
| `backups.daily` | true | Copy conversations, knowledge bases, usage figures and settings once a day; the last three are kept |
| `theme` | `dark` | `dark` or `light` |

## Example: a llama.cpp server and an MCP server

```json
{
  "providers": [
    {"id": "qwen", "name": "Qwen 3.6 (llama.cpp)", "base_url": "http://127.0.0.1:8080/v1",
     "api_key": "", "models": ["qwen3.6-35b-a3b"], "context_length": 65536}
  ],
  "active": {"provider": "qwen", "model": "qwen3.6-35b-a3b"},
  "mcpServers": {
    "filesystem": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "C:/work"],
                   "enabled": true}
  }
}
```

## Other files

| Path | Format | Content |
|---|---|---|
| `SOUL.md` | Markdown | The agent's identity |
| `memory/USER.md`, `memory/MEMORY.md` | Markdown | Persistent memory |
| `personas/*.md` | Markdown with YAML front matter (`name`, `description`) | Personas |
| `skills/<name>/SKILL.md` | Markdown with YAML front matter | Skills |
| `train/datasets/*.jsonl` | One `{"messages": [...]}` object per line | Training datasets kept from Flintbox LoRA |
| `dataprep/projects.json`, `dataprep/folders.json` | JSON | Flintbox Data Prep: saved setups and finished folders |
| `train/jobs/<id>/job.json` | JSON | A job's configuration, state and outputs |
| `backups/*.db`, `backups/settings-*.json` | SQLite, JSON | Backups; restore them in *Settings › Data and backups* |
| `.api-token` | text | The local API's access token (readable only by your account) |
| `logs/audit/audit-YYYY-MM.jsonl` | JSON lines with a hash chain | The audit log; check it with `python -m flintbox --verify-audit <file>` |
| `logs/engine-<id>.log` | text | An engine model's command line, memory plan and llama-server output |

Keys and tokens in `config.json` (`api_key`, `secrets`, engine keys) are stored as `dpapi:…`: encrypted for the
Windows account that saved them. Another account or another computer cannot read them; copy the settings by
entering the keys again. Values you type in the file by hand are encrypted the next time Flintbox saves it.

An organization can fix settings for every user of a computer in `%ProgramData%\Flintbox\policy.json`:
see [Security › Organization policy](security.md#organization-policy).

## Environment variables

See [Architecture › Environment variables](architecture.md#environment-variables).
