# sdlc/

The shared code used by all seven agents, the web page and the tools. It is a Python package: `from sdlc import core`.

| File | What it does |
|---|---|
| `core.py` | Runs a model call through the `claude` CLI: roles, tool limits, sessions, timeouts, retries, budgets, repair, the run record, the approval prompt, subagents |
| `audit.py` | The append-only, hash-chained audit log. `python3 -m sdlc.audit verify [FILE]` checks it |
| `chain.py` | Code fingerprint and staleness (an approved step goes stale when something it builds on changes) |
| `gates.py` | Writes `docs/GATES.md` from the agents' step tables. `python3 -m sdlc.gates` |
| `skipplan.py` | Rules that suggest which steps a project may not need |
| `tokens.py` | Token and cost report from `usage.jsonl`. `python3 -m sdlc.tokens` |
| `portfolio.py` | Portfolio scan of a GitHub account and the container test runner. `python3 -m sdlc.portfolio scan` |
| `subagents.py` | Structured, evidence-checked subagent results and their reconciliation |
| `tool_registry.py`, `tool_registry.json` | What every agent's model call may do, with a test that fails on drift. `python3 -m sdlc.tool_registry` |

Run the tools from the repository root with `python3 -m sdlc.<name>`.
