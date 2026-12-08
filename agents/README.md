# agents/

The seven SDLC agents, one folder each. Each folder has an `agent.py` (the command line and the steps) and, where needed, helper modules.

| Folder | Agent | Run a step |
|---|---|---|
| `triage/` | Work Intake | `python3 agents/triage/agent.py import FILE...` |
| `architect/` | Architect | `python3 agents/architect/agent.py qualify FILE...` |
| `coder/` | Coding | `python3 agents/coder/agent.py understand TICKET` |
| `qa/` | QA | `python3 agents/qa/agent.py scope TICKET` |
| `review/` | Review | `python3 agents/review/agent.py context TICKET --repo PATH` |
| `release/` | Release | `python3 agents/release/agent.py request REQUEST` |
| `sre/` | SRE | `python3 agents/sre/agent.py context SERVICE_ENTRY` |

Every agent imports the shared code with `from sdlc import core` (see `sdlc/`). The prompt templates an agent reads are in `docs/<agent>/`, not here. Run each with no arguments to list its steps.
Outputs go to `$SDLC_WORKSPACE/<agent>/briefs`; without that variable they go to `agents/<agent>/briefs` (git-ignored). The web page sets the variable per project.
