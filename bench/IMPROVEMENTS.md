# pire improvements found (by benchmarking with GLM-5.2)

Concrete, code-referenced issues observed while running the RE benchmark
(`bench/bench.py` against xxd + tiny-AES-c via the MCP server).

## P1 (high) — Ghidra bridge churn: kills the server while it is still loading

`packages/re-agent/src/index.ts`, `GhidraBridge.ensureAlive()`:

- When the headless server is alive but `isProgramLoaded()` is false and a
  target is set, the code immediately does `fuser -k 8089/tcp` and
  restarts. Import + program-load of a ~750 KB binary takes tens of seconds,
  so every `ghidra_decompile`/`ghidra_functions` call during that window
  sees "Ghidra server not reachable", kills the in-flight server, and burns a
  turn. In the 14-turn benchmark both targets spent 3-10 tool calls on this
  and hit the turn cap before finishing.

Fix: when alive-but-loading, poll a bounded window (e.g. up to 30-60 s,
checking `health`/`program_loaded`) before escalating to a kill+restart, and
have `api()` return a distinct "Ghidra still initializing — retry" instead of
"not reachable" so the model doesn't loop.

## P2 (med) — token usage is computed then dropped

`llm.ts` `callLLM()` returns `usage` (prompt/completion tokens) but
`runAgentLoop()` (`mcp-server.ts`) never reads it: `AgentLoopResult` has
`content/toolCalls/turns` only, and `session.prompt` returns no usage.
MCP clients (and benchmarks) cannot measure token cost per run.

Fix: aggregate per-turn usage in the loop and include it in `AgentLoopResult`
+ the `session.prompt` response (and each run's events).

## P3 (med) — `max_output` setting doesn't apply to the MCP path

`cli.ts` sets `PIRE_MAX_OUTPUT` from `~/.pire/settings.json`, but
`mcp-server.ts` never reads it — tool-output truncation there is derived only
from the model context length (`MAX_TOOL_OUTPUT`). So `pire config`'s
"Max tool output" is silently ignored when driving pire over MCP. Unify:
read `PIRE_MAX_OUTPUT` in `mcp-server.ts` too.

## P4 (low) — duplicated context-trimmer

`trimContextMessages()` in `mcp-server.ts` and `trimContext()` in
`pire-reimpl.ts` are ~identical (~80 lines each). Extract to one shared
module.

## P5 (low) — hardcoded TUI version

`pire-pi-tui.ts` hardcodes `const VERSION = "0.89.22"` while
`mcp-server.ts` reads the real `package.json` version. The banner will drift
on the next bump. Read it from package.json like mcp-server does.

## P6 (low) — `as any` schema casts in MCP server

`mcp-server.ts` casts `t.parameters as any` in `initialize`/`tools/list`.
TypeBox schemas could be emitted without the cast. Cosmetic.

## P7 (benchmark finding) — agent burns the whole budget without saving findings

At 14 turns both runs did real triage + ~12 decompiles but never wrote
`analysis.md`. Model never treats artifact-writing as a hard deliverable; pair
with a lower effective turn cap is fatal. The task prompt now marks the write as
MANDATORY; the agent would also benefit from an end-of-budget nudge in
`RE_SYSTEM_PROMPT` (e.g. "with <=3 turns left, stop exploring and write
your findings to a file").

## P8 (nice-to-have) — MCP has no mid-run streaming

`session.prompt` resolves only when the whole agent loop finishes; long runs get
no incremental events over TCP/HTTP. Adding `notifications`-style progress
would let clients render/stream and let a benchmark observe partial progress.

## P9 (benchmark finding) — GLM-5.2 default id vs provider

After `--config` default was set to `GLM-5.2-max`, the current provider
(`/v1/models` on VM3) has no `GLM-5.2-max` id (it has
`GLM-5.2`, `GLM-5.2-thinking-high`, `GLM-5.2-non-thinking`).
Benchmark was run with explicit `model: GLM-5.2`. Confirm the intended id.
