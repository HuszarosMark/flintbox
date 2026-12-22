# Configuration

All five programs share `~/.flintbox/config.json` (or `$FLINTBOX_HOME/config.json`). Everything in it can be set from the
Settings views; this page is the reference for editing it directly. Flintbox re-reads the file when its modification
time changes. Keys you leave out take their default values.

## Reference

| Key | Default | Meaning |
|---|---|---|
| `providers[]` | `local` (`http://127.0.0.1:8080/v1`), `ollama` (`http://127.0.0.1:11434/v1`) | Model connections: `id`, `name`, `base_url`, `api_key`, `models[]`, `context_length`, optional `headers{}` |
| `active.provider` / `active.model` | `local` / `""` | The chat model |
| `subagent.provider` / `subagent.model` | `""` | Model for subagents; empty means the chat model |
| `permission_mode` | `ask` | `plan`, `ask`, `auto_edit`, `yolo` |
| `temperature` | 0.6 | Sampling temperature for the agent |
| `max_tokens` | 4096 | Maximum answer length per model call |
| `max_iterations` | 60 | Tool-loop limit per turn |
| `auto_verify` | false | The *Verify* switch |
| `verify_rounds` | 2 | Fix-and-verify rounds after a FAIL |
| `max_parallel_subagents` | 2 | Subagents running at once |
| `deferred_tools_threshold` | 12 | Above this number of MCP tools, schemas are loaded on demand |
| `tool_output_limit` | 12000 | Characters of a tool result passed to the model |
| `compact_at` | 0.78 | Fraction of the context window that triggers trimming and compaction |
| `default_workspace` | your home folder | Working folder for new sessions |
| `secrets{}` | `GITHUB_TOKEN`, `BRAVE_API_KEY`, `TAVILY_API_KEY`, `HF_TOKEN` | Referenced as `${NAME}` in headers and MCP configurations |
| `rag.k` | 5 | Excerpts returned per knowledge search |
| `rag.max_chars` | 9000 | Characters of excerpts passed to the model |
| `web.engine` | `auto` | `auto`, `tavily`, `brave`, `searxng`, `duckduckgo` |
| `web.searxng_url` | `""` | Your SearXNG instance |
| `skill_dirs[]` | `~/.claude/skills` | Extra folders scanned for skills |
| `marketplaces[]` | `anthropics/claude-plugins-official`, `anthropics/skills` | Plugin and skill marketplaces (`name`, `repo`) |
| `plugins{}` | `{}` | Installed plugins and their enabled state |
| `mcpServers{}` | GitHub (remote, built in) | MCP servers in the Claude Desktop format: `command` / `args` / `env` for stdio, `type` + `url` + `headers` for HTTP/SSE, `enabled` |
| `engine.llama_dir` | `""` | llama.cpp folder for the Flintbox engine; empty means automatic discovery |
| `engines[]` | `[]` | Flintbox engine models: `id`, `name`, `gguf`, `port`, `ctx`, `kv`, `ncmoe`, `ngl`, `loras[]` (`path`, `scale`), `draft`, `extra`; each also appears as a provider with `engine` set to its id |
| `train.output_dir` | `""` | Default output folder for trainings and builds; empty means `~/.flintbox/train/jobs` |
| `train.backend` | `"windows"` | Where Model Builder trains: `windows` (`~/.flintbox/train-env`) or `wsl` (an environment inside WSL 2) |
| `train.wsl_distro` | `""` | The WSL distribution for `wsl`; empty means the first one `wsl -l` lists |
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

## Environment variables

See [Architecture › Environment variables](architecture.md#environment-variables).
