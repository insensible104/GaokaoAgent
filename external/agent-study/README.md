# Agent Source Study Checkout

This directory contains local shallow clones used for source reading and runnable learning exercises. The parent repository ignores the nested clones; keep the manifest and study notes in `C:\PathFinder\docs`.

## Checked Out Projects

| Directory | Repository | Role |
| --- | --- | --- |
| `agent-learning-hub` | `datawhalechina/Agent-Learning-Hub` | Agent capability learning map |
| `learn-claude-code` | `shareAI-lab/learn-claude-code` | Incremental Harness implementation course |
| `12-factor-agents` | `humanlayer/12-factor-agents` | Production Agent engineering principles |
| `nanobot` | `HKUDS/nanobot` | Long-running personal Agent runtime |
| `claude-code-official` | `anthropics/claude-code` | Official Claude Code reference, availability may change |
| `claude-code-reconstructed` | `pengchengneo/Claude-Code` | Non-official TypeScript/Bun source-map reconstruction for study |
| `opencode` | `opencode-ai/opencode` | Archived OpenCode history; current README points to Crush, so use as historical comparison |
| `gemini-cli` | `google-gemini/gemini-cli` | TypeScript Core, policy, MCP, checkpoint and telemetry |
| `cline-cli` | `cline/cline` | Plan/Act, headless CLI, checkpoints and teams |
| `gemini-langgraph-legacy` | `google-gemini/gemini-fullstack-langgraph-quickstart` | Legacy adapter comparison only |

All clones were created with `git clone --depth 1` on 2026-08-10. Use `git -C <directory> fetch --depth 1 origin <branch>` when refreshing a study target; do not silently mix versions in notes.

## Shallow Clone Heads

| Directory | HEAD |
| --- | --- |
| `agent-learning-hub` | `dddf777` |
| `learn-claude-code` | `7b564c3` |
| `12-factor-agents` | `d20c728` |
| `nanobot` | `71a99b0` |
| `claude-code-official` | `2bb6069` |
| `claude-code-reconstructed` | `b78dd22` |
| `opencode` | `73ee493` |
| `gemini-cli` | `cf22ac7` |
| `cline-cli` | `149abb0` |
| `gemini-langgraph-legacy` | `e34e569` |

## Study Order

1. `learn-claude-code`: implement the smallest loop before reading advanced projects.
2. `claude-code-reconstructed`: read `QueryEngine`, `Tool`, `context`, hooks, compaction and coordinator.
3. `gemini-cli`: read Core, policy, confirmation bus, MCP, checkpoint and session management.
4. `opencode`: read permission matching, session persistence, custom tools and compaction.
5. `cline-cli`: read Plan/Act, shadow Git, headless NDJSON, hub and team execution.
6. `nanobot`: compare long-running channels, bus, provider, memory and automation.
7. `Agent-Learning-Hub` and `12-factor-agents`: use as the abstraction and evaluation checklist.
8. `gemini-langgraph-legacy`: preserve only as a PathFinder compatibility reference.

## Evidence Rules

- A README feature list is an orientation signal, not proof of implementation behavior.
- For each mechanism, record the source file, call path, state contract, failure path and one runnable test.
- Do not copy code from the reconstructed Claude Code repository into PathFinder.
- Do not treat a fixture, replay, smoke test or benchmark as evidence of improved Gaokao admission outcomes.
