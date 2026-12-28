# Writing a plugin

Flintbox reads plugins in the format of Claude Code. A plugin is a folder; whatever of these it holds goes live when it is
installed:

```
weekly-report/
  .claude-plugin/plugin.json      {"name": "weekly-report", "description": "…", "version": "1.0.0"}
  skills/report/SKILL.md          a skill: procedure the model loads when the task fits its description
  commands/standup.md             a slash command: /standup in the chat box
  agents/reviewer.md              a role for subagents (delegate_task)
  .mcp.json                       MCP servers: tools of other programs
```

Plugin hooks (`hooks/`) are not supported; Flintbox ignores them.

## Skills

```markdown
---
name: report
description: Writes the weekly status report from the git log. Use when the user asks for a weekly or status report.
---
1. Run `git log --since="1 week ago" --oneline`.
2. Group the commits by topic …
```

The model sees only the `name` and `description` of every skill until it decides to use one, so the description says
**when** the skill applies. Files next to `SKILL.md` (templates, scripts) can be read with the skill.

## Commands

`commands/<name>.md` becomes `/<name>`. Its text is sent as the request; `$ARGUMENTS` is what you typed after the
command, `$1`, `$2` … its words. `description` and `argument-hint` in the front matter are shown in the chat box's list.

## Agents

`agents/<name>.md`: front matter `name`, `description` and optionally `tools`; the text is the role's instructions. The
model can hand a part of the work to such a subagent.

## MCP servers

`.mcp.json` (or `mcpServers` in `plugin.json`) in the Claude Desktop format: `command`, `args`, `env` for a program that
Flintbox starts, `type: "http"` and `url` for a running server. `${CLAUDE_PLUGIN_ROOT}` is the plugin's folder.

Values that the user gives are written as `${NAME}`; with `${NAME:-}` it may stay empty, and a header without a value is left out.

## Check it

```powershell
python -m flintbox --check-plugin C:\work\weekly-report
```

It lists what Flintbox found and every problem that would leave a part out or misread it: a skill without a description,
a missing `SKILL.md`, invalid JSON, an MCP server without a command or address, a name that is not a plain folder name. The
exit code is 0 when there is none.

## Installing your own

Put the plugin in a git repository with a `.claude-plugin/marketplace.json` that lists it, and add the repository under
`marketplaces` in [the configuration](configuration.md) (`{"name": "mine", "repo": "me/my-plugins"}`). It then appears in
*Extensions* like the official ones. A skill alone can also go straight into `~/.flintbox/skills/<name>/SKILL.md`.

## What a plugin can do

A plugin is trusted code. Its MCP servers run as programs with your Windows account's rights, and its skills and commands
become instructions for the model. Install only what you would run yourself, and read it first. The
[guard](security.md#prompt-injection-guard) treats MCP results as outside content: after them, commands, changes made by
MCP tools and new memories ask you first. An organization can forbid installing plugins (`"plugins": false` in the
[policy](security.md#organization-policy)).
