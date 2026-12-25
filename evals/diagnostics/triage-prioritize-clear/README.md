# Triage prioritization: local 3B diagnosis

Case: `triage-prioritize-clear`. Each JSON file here contains the exact `claude -p` prompt and the unmodified assistant message from the Claude CLI session transcript, including `stop_reason` and token usage. `4k-*` and `8k-*` are the earlier runs; `inline-*` are the paired retests after the targeted change. `draft` and `repair` are separate model calls. The exporter records whether Claude auto-memory was injected without copying that private memory into this repository.

| Run | Auto-memory | Draft/repair stop | Final check failure |
| --- | --- | --- | --- |
| Original 4K | yes | `end_turn` / `end_turn` | SHOP-2 was `Next` despite `Needs detail` readiness |
| Original 8K | yes | `end_turn` / `end_turn` | SHOP-2 and SHOP-4 ranked above their dependency SHOP-1 |
| Isolated, compact facts, 4K | no | `end_turn` / `end_turn` | SHOP-2 listed twice |
| Isolated, compact facts, 8K | no | `end_turn` / `end_turn` | SHOP-2 and SHOP-4 still ranked above SHOP-1 |

The original 8K draft started with the literal word `assistant`, invented details such as a pending feedback slice and a draft diagram, and gave SHOP-4 `Start now` despite `Needs detail` readiness. Those unrelated details appeared in Claude's project auto-memory; they were absent from the case inputs. The evaluation harness had launched agents from the repository directory. It now sets the working directory to each scratch workspace, so that repository auto-memory is absent from the retests.

The prompts originally named `issues.json` and `issue-readiness.md` by path. The model made zero `Read` tool calls, so it did not retrieve their contents. For Ollama, Triage now supplies a compact JSON summary computed from those files and asks for plain integer ranks. This corrected several formatting and fact errors in the 4K retest, but neither retest passed `check_plan` after repair.

All eight captured model messages stopped with `end_turn`; none stopped for `max_tokens`. The retest repair calls reported 3,155 input and 293 output tokens at 4K, and 3,160 input and 265 output tokens at 8K. Truncation is not supported by this evidence. The remaining failures concern issue uniqueness and dependency ordering. No full gate was rerun, and the local 3B gate status remains `regression`.

## Source-based checks and raw proposals

The checker already rejected duplicate IDs and ranked prerequisites using `issues.json`. It now also checks each displayed **Depends on** cell against that source and rejects rank cells such as `1.`. It does not choose between conflicting duplicate recommendations or silently reorder rows. Each evaluation run saves its raw draft, raw repair, check messages and final text in the scratch workspace; the [4K](strict-4k) and [8K](strict-8k) retest files are preserved here.

| Retest | Final check result |
| --- | --- |
| 4K, source-based checks | SHOP-4 was `Next` while readiness was `Needs detail` |
| 8K, source-based checks | SHOP-2 displayed `none` for **Depends on**, but the register says `SHOP-1` |

Both final proposals remain rejected. The full Phase 15 gate was not rerun.
