"""Orchestration: subagent delegation and independent verification."""
from __future__ import annotations

import json

from . import ToolContext, ToolError, tool


@tool("delegate_task", "Delegate self-contained work to subagents with fresh context. Each task runs its own "
      "agent loop and returns a concise report. Independent tasks run in parallel. Give each a complete goal and "
      "all context it needs (it cannot see this conversation). Roles: 'worker' (can edit/run), 'explorer' "
      "(read-only research/code search), 'verifier' (runs tests, checks claims, read-only on files), or any extra "
      "subagent type listed in your system prompt (from installed plugins).",
      {"properties": {"tasks": {"type": "array", "items": {"type": "object", "properties": {
          "goal": {"type": "string"}, "context": {"type": "string"},
          "role": {"type": "string", "description": "worker | explorer | verifier | plugin agent name"}},
          "required": ["goal"]}}}, "required": ["tasks"]}, risk="meta", toolset="orchestration")
async def delegate_task(ctx: ToolContext, tasks: list):
    if isinstance(tasks, str):
        tasks = json.loads(tasks)
    if isinstance(tasks, dict):  # one task without the list around it
        tasks = [tasks]
    if ctx.depth >= 1:
        raise ToolError("Subagents cannot delegate further. Do the work yourself.")
    if not tasks or len(tasks) > 6:
        raise ToolError("Provide 1-6 tasks")
    tasks = [{"goal": t} if isinstance(t, str) else t for t in tasks]
    for i, t in enumerate(tasks, 1):  # before any of them starts: one that fails later would leave the others working unseen
        if not isinstance(t, dict) or not str(t.get("goal") or "").strip():
            raise ToolError(f"Task {i} has no goal. Each task is an object with \"goal\" (what to do), and optionally \"context\" and \"role\".")
        t["goal"] = str(t["goal"])
    results = await ctx.agent.run_subagents(tasks, ctx)
    return "\n\n".join(f"### Subagent {i + 1} ({t.get('role', 'worker')}): {t['goal'][:80]}\n{r}"
                       for i, (t, r) in enumerate(zip(tasks, results)))


@tool("verify_work", "Spawn an independent verifier that checks your work against the original request: it "
      "re-reads changed files, runs the given checks (tests, build, lint, scripts) and reports PASS/FAIL with "
      "evidence. Use before declaring a non-trivial task done.",
      {"properties": {"request": {"type": "string", "description": "what the user asked for"},
                      "claims": {"type": "string", "description": "what you did / claim works"},
                      "checks": {"type": "string", "description": "commands or steps to verify"}},
       "required": ["request", "claims"]}, risk="meta", toolset="orchestration")
async def verify_work(ctx: ToolContext, request: str, claims: str, checks: str = ""):
    if ctx.depth >= 1:
        raise ToolError("Subagents cannot spawn verifiers.")
    return await ctx.agent.verify(request, claims, checks, ctx)
