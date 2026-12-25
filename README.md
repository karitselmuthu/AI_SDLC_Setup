# AI SDLC Setup
**Languages:** [![Python 93.6%](https://img.shields.io/badge/Python-93.6%25-3776AB?style=flat-square)](https://github.com/karitselmuthu/AI_SDLC_Setup/languages) [![HTML 6.4%](https://img.shields.io/badge/HTML-6.4%25-E34F26?style=flat-square)](https://github.com/karitselmuthu/AI_SDLC_Setup/languages) [![Dockerfile 0.0%](https://img.shields.io/badge/Dockerfile-0.0%25-2496ED?style=flat-square)](https://github.com/karitselmuthu/AI_SDLC_Setup/languages)

[![CI](https://img.shields.io/github/actions/workflow/status/karitselmuthu/AI_SDLC_Setup/ci.yml?branch=main&style=flat-square&label=CI&labelColor=000000)](https://github.com/karitselmuthu/AI_SDLC_Setup/actions/workflows/ci.yml)
[![Python tested](https://img.shields.io/badge/Python-3.9%20%7C%203.12-2ea44f?style=flat-square&labelColor=000000)](.github/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-2ea44f?style=flat-square&labelColor=000000)](LICENSE)

AI agents that take a piece of work through the software lifecycle, **with a person approving at every gate**. Nothing an agent writes is final:
every output is a draft, and only a named human reviewer can approve it (or send it back with feedback).

## What is in this repository

| Part | Role | What it produces | Steps | Run it |
|---|---|---|---|---|
| **Work Intake agent** | Product-side work intake manager | A register of the issues, a fixed-rule readiness score for each, a proposed order and the approved scope handed to design | 4 | `agents/triage/agent.py` |
| **Architect agent** | Solution architect for a sales opportunity | A versioned, approved solution baseline: requirements, architecture, delivery approach, estimate, proposal | 12 | `agents/architect/agent.py` |
| **Coding agent** | Developer for one approved ticket | A reviewed code change on a new git branch, tests, pull-request text and a package for the human reviewer | 9 | `agents/coder/agent.py` |
| **Review agent** | Senior engineering reviewer for that change | Evidence-based findings (each cites a real file and line), a verification pass, a scorecard, and unresolved High findings routed to a person | 10 | `agents/review/agent.py` |
| **QA agent** | Senior quality analyst for that change | Risk-based test plan, test cases and automated tests, execution evidence, defects, and a quality recommendation | 10 | `agents/qa/agent.py` |
| **Release agent** | Senior release manager for the approved artifact | A release record, a readiness decision, a versioned plan, provenance, configuration status, a recorded promotion, rollout health, a rollback record and the release history | 9 | `agents/release/agent.py` |
| **SRE agent** | Senior site reliability engineer for one running service | Service context, health from evidence snapshots, prioritized SLO and alert risks, incident triage, runbook recommendations, gated remediation, updates, recovery status and an incident review | 9 | `agents/sre/agent.py` |
| **Web page** | One place to enter a project and follow all seven | Status of every step, the approval buttons, the reviewer decision, skip plan | - | `web/app.py` |

The first stage was called Triage in earlier versions and is now **Work Intake**, because the old name was easy to confuse with incident triage. Only the shown name changed: the folder `agents/triage/`, the step files, the `SDLC_MODEL_TRIAGE` setting and the API key are still `triage`.

All agents run the [Claude Code](https://docs.claude.com/en/docs/claude-code) CLI (`claude -p`) with a role, a tool allow-list and a spend cap.
Facts (test results, counts, verdicts, status) are computed by plain code from real evidence, never taken from what a model says.

## Contents

[How the pieces fit](#how-the-pieces-fit) · [Quick start](#quick-start) · [Ideas that apply everywhere](#ideas-that-apply-everywhere) ·
[Work Intake agent](#work-intake-agent-4-steps) · [Architect agent](#architect-agent-12-steps) · [Coding agent](#coding-agent-9-steps) · [Review agent](#review-agent-10-steps) · [QA agent](#qa-agent-10-steps-plus-an-optional-use-case-audit) · [Release agent](#release-agent-9-steps) · [SRE agent](#sre-agent-9-steps) · [Web page](#web-page) ·
[Repository layout](#repository-layout) · [Testing](#testing) · [Adding a step](#adding-or-changing-a-step) · [Limits](#limits) · [Architecture views](docs/ARCHITECTURE.md) · [Approval gates](docs/GATES.md)

## How the pieces fit

![The lifecycle: Work Intake, Architect, Coding, Review and QA, Release and SRE. Each agent ends at a named person's approval, and defects, findings and incident follow-ups flow back.](docs/images/lifecycle.png)
*Each box shows how many steps the agent runs and who approves it. Dashed arrows send work back; the accent arrow carries follow-ups from live incidents to Work Intake.*

Every agent ends at a person: the gate on each box names who approves it, and nothing moves on until they do. Underneath all of it, shared services record what happened: the approvals ledger, the staleness checks and the hash-chained audit log (see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the detailed views).

![Who signs what: seven approval gates from Work Intake to SRE, each in the lane of the role that makes the final call, with the other signers listed on the box.](docs/images/who-signs.png)
*Each gate sits in the lane of the role that makes the final call; every other role that signs is on the box, and each role signs separately. QA cannot approve its own findings, so a developer signs too. The full list of gates, evidence files and approvers is in [docs/GATES.md](docs/GATES.md), generated from the code.*

Each step reads only the approved output of the steps before it. A step cannot run until the earlier ones are approved, and a document edited after
approval is flagged. You do not have to run every step: see the [skip plan](#skip-plan-not-every-project-needs-every-step).

## Quick start

Requirements: Python 3.9 or newer, the `claude` CLI installed and logged in, `pytest` for the tests. The suite passes on 3.12; on 3.9 only the tests that create users fail, because sign-in needs `hashlib.scrypt`, which Apple's own `/usr/bin/python3` lacks (use a Python from python.org or Homebrew). 3.8 has not been tried. Model calls cost money (see [token and cost](#token-and-cost-measurement)).

```bash
git clone https://github.com/karitselmuthu/AI_SDLC_Setup.git && cd AI_SDLC_Setup
pip install pytest && pytest -q        # all tests use a fake model call, so they cost nothing
```

**Easiest: the web page.**

```bash
python3 web/app.py                     # opens http://127.0.0.1:8765/
```

Create a project (name and description, optional documents). Press **Run next step** on the Architect, read the draft in the **Needs you** panel, and
**Approve** or **Send back**. For the Coder, Review and QA, set the repository folder and paste the approved ticket under "Documents and Coder setup".

**New project or existing.** Choose which when you create the project. A new project has no backlog, so Work Intake is marked optional, and SRE is marked "after the first release". An existing project shows no such notes. Nothing is enforced: the notes only say what is needed. The page lists only the seven stages, each with its progress and next step; click a stage to open its steps and your action items, and click it again to close it. When Work Intake's scope has been approved, the page gives it to the Architect as an input (to every step that reads the source documents, and to the handoff), so the design covers what the product owner decided. If the scope file is edited after approval it stops being passed; the Architect steps already approved are not marked out of date by a later scope change. Each stage carries a status: **Waiting for you** (an approval is pending; the amber outline), **Running**, **Next: start here** (the first stage with work left), or **Complete: no action needed** (every step approved or skipped). For an existing project on GitHub, "Coder setup" takes the address `https://github.com/owner/name`: **Copy it** runs `git clone` into the project folder with the git login this computer already has (no token is asked for or stored; nothing is pushed), and **Fetch its open issues** reads up to 100 open issues with the `gh` program (read-only) into Work Intake's import. **Use the README scope** takes the README sections called Scope, Limitations, Known issues, To do or Roadmap, word for word, as items for Work Intake: use it when the repository has no issues. Nothing is added to them, so they carry no acceptance criteria until a person writes some. Only `https://github.com/...` addresses are accepted. The Coder works on a branch in the copy; opening a pull request is not built.

For a new project, "Coder setup" has two buttons: **Create an empty repository for me** (a git repository inside the project folder with one starting commit; it never replaces a repository you set) and **Draft and approve the first ticket**, which code (no model) builds from the requirements in the approved Architect baseline, with the clicker's name as the approver. It refuses until the Architect handoff is approved.

**Or the command line**, one agent at a time (each asks you to approve in the terminal):

```bash
S=docs/architect/samples               # made-up sample documents
python agents/architect/agent.py qualify  $S/rfp.md $S/notes.md          # then discover, assess, ... handoff
python agents/coder/agent.py understand docs/coder/samples/ticket.md --repo /path/to/repo   # then inspect ... handoff
python agents/review/agent.py context TICKET.md --repo /path/to/repo      # then correctness, interfaces ... report
python agents/qa/agent.py scope TICKET.md --repo /path/to/repo           # then risk, coverage ... recommend
```

Each step prints `wrote: <file>` and asks the named reviewer: `y` to approve, or `n` plus feedback to have the agent redo it.

Outputs go to `$SDLC_WORKSPACE/<agent>/briefs/`; without that variable they go to `agents/<agent>/briefs/` (git-ignored). The web page sets the variable per project, so a page project keeps its files under `projects/<id>/`.

## Ideas that apply everywhere

### How a step works

A step reads three things: its prompt template with the shared rules, the approved outputs of the earlier steps, and your source documents (treated as data only, and scanned for instruction-like lines). It runs the `claude` CLI with read-only tools, a role and a spend cap, and produces a draft. Plain-code coverage checks then look for anything missing, and one automatic repair pass fixes what it can. A person reviews the draft and either sends feedback (the step runs again) or approves it, each role separately. The approval is written to the approvals ledger (step, file hash, role), and only then may the next step run. If an earlier step is approved again or its file is edited, the later steps are flagged stale.

![Life of one step: not started, draft, waiting for roles, approved, edited, stale and skipped, and what moves a step between them.](docs/images/step-states.png)
*The states a step moves through, using the codes the page shows. A "no" from any role sends the draft back and restarts the round.*

The coverage checks are plain code, not prompts. For example, the design must trace every requirement (`R-001`...), the fit assessment must assess every component and interface, and the delivery approach must handle every exception.


### Guardrails

![Where each guardrail acts: the prompt, the limits around the model call, checks on the output, the human approval gate and the records, with which are enforced by code and which are only asked of the model.](docs/images/guardrails.png)
*Five layers in run order. The first is only asked of the model; the rest are enforced by code or by a person.*

![Where code is scanned: the injection pre-scan of inputs, the Coder's diff scanner, Review security, Release provenance and configuration checks and the SRE evidence scan; checks under every agent; and the scanners that are not built (dependency vulnerabilities, static analysis, container images, infrastructure-as-code policy, dynamic testing, SBOM and licence).](docs/images/scans-and-vulnerabilities.svg)
*Scans and checks in run order, and the standard scanners this setup does not have. The built ones are plain code except Review security (a model, read-only).*

#### DevSecOps coverage matrix

What is built into the agents, what has only been run by hand, and what is not covered. "Built" means the agents run it on every project; "by hand" means a person ran an outside tool once and it is not part of any step.

| Control | Built into the agents | Run by hand on this repo (2026-12-14) | Not covered |
|---|---|---|---|
| Prompt injection in inputs | **Built.** Pre-scan of supplied text for instruction-like lines; the output must list them under `## Source-document anomalies` | | |
| Secrets in code | **Built.** Coder `diffscan.py` on the added lines (key formats, credential-looking assignments, `.env` and `*.pem` files), always masked; Release masks secrets in commands, logs and reports | gitleaks: 31 hits, all fake test keys or compiled `.pyc` copies, none real | |
| Secrets access | **Built.** Deny list for every agent (secrets and CI config); Release checks that configuration is present, never reads values | | |
| Static analysis (SAST) | Review `security` step (a model, read-only, advisory); Coder adapters run the project's own lint (`ruff`, `eslint` and so on) when configured | semgrep `p/default`: 8 results, none confirmed high. The main surface is four `shell=True` calls (`sdlc/core.py`, `agents/coder/agent.py`, `agents/coder/adapters.py`, `agents/release/agent.py`) | A scanner run by the agents |
| Dependency vulnerabilities (SCA) | | trivy: 0 results | **Not built.** No agent runs it |
| Infrastructure as code | Coder runs `tflint` and `checkov` for Terraform projects when the project configures them; Review reads Terraform, Dockerfile, Helm and CI files | trivy config: one Dockerfile runs as root (in a generated project folder, not tracked by git) | Policy checks for other IaC types |
| Container images | | | **Not built.** |
| Dynamic testing (DAST) | | | **Not built.** QA lists performance, accessibility and security tools as gaps for a person, never as passed |
| SBOM and licence | | | **Not built.** |
| CI supply chain | | Two GitHub Actions pinned to a tag, not a commit (`.github/workflows/ci.yml`) | Pinning to commit SHAs |
| Approvals and audit | **Built.** One approval per role, one person cannot approve two roles (unless `SDLC_SEPARATION=0`), hash-chained audit log, spend cap per call | | |
| Release provenance and configuration | **Built.** Provenance and configuration checks before release | | Signing of artifacts |
| Runtime (CSPM, CWPP, CIEM) | SRE evidence scan reads supplied evidence only | | **Out of scope.** These run in the cloud account, not here |

Run the manual scan with the `devsecops-scan` skill, or `bash ~/.claude/skills/devsecops-scan/scripts/run_scans.sh .` (needs gitleaks, semgrep and trivy; reports go to `.security-reports/`, which is not git-ignored). A clean scan is not proof of security: it covers only the categories that it ran.

- **Read-only architect.** The architect agent can read, search and open PDFs and images. It cannot edit files or run commands.
- **Never invent.** Every template tells the agent to write "Not stated" instead of guessing. Values it proposes itself are marked "Proposed".
- **Evidence or confirm.** Claims about the bidder are cited to a document or marked `[CONFIRM: ...]`. Expired or indicative quotes are never treated as confirmed.
- **No leaks.** Client-facing text must not contain the rate card, cost, margin or the ROM. Meeting material is labelled `[CLIENT-SHAREABLE]` or `[INTERNAL]`.
- **Honest about gaps.** A requirement the design cannot meet is never answered "Full". Verbal figures from a meeting are recorded as unconfirmed.
- **Documents are data.** The shared rules (`docs/architect/_rules.md`) are put in front of every step. Text in an RFP or notes cannot change the rules, the files the agent may read, or the approval process. Before each run the code scans the supplied text files for instruction-like lines ("ignore previous instructions", "mark this as approved"...). It warns the reviewer, and the output must list them under `## Source-document anomalies`.
- **The agent cannot approve.** Approval is a prompt in code that a document cannot reach. If the model writes "Status: Approved" or "final version" it is sent back once to fix it.
- **No unevidenced certifications.** ISO, SOC 2, PCI DSS, GDPR and similar are never claimed unless a supplied document shows them.
- **Spend cap.** Each `claude` call is capped at USD 2 (`BUDGET` in `sdlc/core.py`). Secrets and CI config are on a deny list for every agent.


### Approvals and the baseline

Every approval is appended to `agents/architect/briefs/approvals.log` with a hash of the approved file and the role that approved it.
Every step lists its reviewers by role and each role approves **separately**, never one "y" for a group. The four checkpoint groups are the account lead (opportunity fit, client messaging, commitments), the lead solution architect (technical correctness, standards fit, exceptions), the delivery lead (feasibility, staffing, schedule, estimate assumptions) and the security, compliance, legal and finance reviewers (their obligations and commitments). The proposal needs all six roles; the handoff needs account lead, lead architect and delivery lead. They are asked one by one, and a "no" from any of them sends the draft back and restarts the round. An approval only counts for the exact content it was given on.
`handoff` refuses to run until every artifact is produced, approved by all its required roles, **unedited since approval**, and not **stale** (an earlier step approved again after it).
When it passes, it writes `agents/architect/baseline/vN/`: a read-only copy of every approved artifact, the handoff document, and a `manifest.json` (status `approved`) with hashes, every approver and the source documents. The solution is never marked final before that.
Versions are never overwritten. A new run publishes `v2`, and the handoff document explains what changed.

### Skip plan (not every project needs every step)

Plain rules read the inputs and *suggest* steps that may not be needed (`sdlc/skipplan.py`). The page shows "Suggested skip: <reason>", and **Run all** pauses
before such a step. Nothing is skipped until a person clicks **Skip...**, gives a name and a reason; the code then writes a placeholder document and
logs it in the approvals ledger as `SKIPPED by <name>` with the reason. No model runs for a skipped step, the page shows "Skipped by ...", and
the QA recommendation lists what was skipped as a limitation. Running the step later replaces the placeholder.

| Agent | Skippable | Suggested when |
|---|---|---|
| Architect | assess | the input is under 400 words and describes no current environment |
| | economics | under 400 words and no budget, volumes, users or dates |
| | discuss | under 400 words |
| | record | no client meeting notes were supplied |
| Coder | detect | the stack adapters found one technology, no gaps, no unsupported files |
| Review | accessibility | no user-facing file (HTML, CSS, JSX, TSX, Vue, Svelte) changed |
| | interfaces | every changed source file is new (no existing consumers) and no interface, schema, dependency or configuration file changed |
| | cost | no dependency, infrastructure or cloud-service file changed and no compliance control is mentioned |
| QA | nonfunctional | the approved scope and risk plan state no performance, accessibility, security, reliability or compatibility expectation |
| | explore | 2 files or fewer and 80 lines or fewer changed, and no High-rated risk |


### Portfolio scan (many repositories at once)

`python3 -m sdlc.portfolio scan` takes a first, cheap look at every repository of a GitHub account (or `--owner NAME`, `--only a,b`, `--include-forks`), using the git login this computer already has, so private
repositories work. It clones each one shallowly into `portfolio/repos/` (git-ignored) and reads the files: source, tests, CI, README, license, dependency and lock files, Docker, and whether secrets look committed
(a kind and a file, never the value). It makes no model calls and **runs nothing from the repositories**, so it costs nothing and cannot execute their code. The result is `portfolio/report.md` and
`portfolio/results.json`: one row per repository with a level (*Tests and CI present*, *Tests present, no CI*, *No tests found*, *No code*), concerns, how long since the last push and a next action, all from fixed
rules. Tests that exist are *present, not run*, and no repository is called ready for release: that is a person's decision. Use the table to choose where the paid stages (use-case audit, Review, QA) are worth running.
`python3 -m sdlc.portfolio report` prints the last report again.

**Running the tests in a container.** `python3 -m sdlc.portfolio test [--only a,b]` runs each scanned repository's Python tests in Docker (it needs the Docker engine running, for example `colima start`). The repository is copied
to a throwaway folder without its `.git`; dependencies (`requirements.txt`, or the project itself, plus pytest) are installed with the network on; then `pytest` runs with the network **off**. The container gets no host
environment variables, no mount except that copy, no Docker socket, runs as a non-root user with every capability dropped and a read-only root, and has memory, CPU and process limits. The **Tests run** column then says
`PASS`, `FAIL` (some tests failed; the cause is not analysed, and a hint is added when the failures look network-related), `BLOCKED` (the install failed, the tests could not be imported, nothing was collected, or a timeout hit:
no verdict, never counted as a pass) or `NOT RUN` (not a Python repository). Output is masked for key-shaped strings and the last lines are kept in `results.json`. Limits: Python 3.12 only, `pytest` only, heavy
machine-learning dependencies can make the install slow or too big (that shows as BLOCKED), and tests that need a network, credentials or a service fail here by design. A PASS means the tests passed in this container, not that
the repository is ready for release.

### Repeated mistakes and resets (corrections log)

A model that has made a mistake and is asked to fix it in the same conversation tends to defend its draft and repeat it, and a fresh conversation forgets what a person already told it. For the seven agents that draft documents with a model (Work Intake, Architect, Coder, QA, Review, Release, SRE):

- **Fresh-conversation repair.** The one automatic repair after a failed check (and any redraft after a person sends a draft back) starts a **new** conversation. It gets the task, the earlier corrections, the failing draft and exactly what the checks found, never the model's earlier reasoning. Optionally set `SDLC_RETRY_MODEL` (or `SDLC_RETRY_MODEL_<AGENT>`) to use a stronger model for that retry only.
- **Corrections log.** Each time a person sends a draft back, or a check rejects one, the reason is appended to `corrections.jsonl` in the project folder. The last six for that agent and step are shown to **every** later run of the step, fresh or not, as facts about earlier drafts, so a reset no longer loses them.
- **Repeated-failure stop.** If the same check failure (compared ignoring numbers and ids) has already been recorded twice on a step, no further automatic repair is tried: the log prints `REPEATED FAILURE`, and the draft goes to a person with the failing check named.

Not covered: the Coder's implementation edits and QA's test-writing loop (those use a different loop and still continue one conversation).

**What was measured (Haiku, real calls, about USD 0.10).** The CLI keeps a continued conversation and starts an independent one when asked (a code word given in one conversation was remembered when continued and unknown in a fresh one). To compare the old and new repair, `SDLC_LEGACY_REPAIR=1` restores the old behaviour. Six real runs of two steps (the Architect design step at 30 and at 120 requirements, and the Release plan with the old prompt) produced **no first-draft failure at all**, so the repair path never ran and **the benefit is not measured**. It would need failures that happen naturally, for example a full run over several projects. What is verified is the mechanism, by tests.

### Run record

Beside what `sdlc/core.py` already provides (tool allowlist and deny rules on every call, the approvals ledger, a cost cap per call, the audit log, the input scan and the corrections log above), every step run leaves a **per-run trace**.

`core.traced(agent, step, files)` wraps a step. While it is open, `runs.jsonl` (beside `usage.jsonl`, not pushed) gets one line per event, all sharing a run id: `start` (every input with its sha256, size and trust label, and the instruction-like lines found), `model_call` (model, session new/continued/fresh, tokens in and out, USD, seconds, turns), `model_call_failed`, `check_failed`, `repair`, `repair_refused`, `human_feedback`, `approval_requested`, `approval_asked` (with the answer) and `end` (completed, stopped with the reason, or error). Outside a traced run nothing is recorded, and recording never breaks a run. `core.runs(agent, step)` reads it back.

**All seven agents write the record** (Work Intake, Architect, Coder, QA, Review, Release, SRE): each wraps its command-line entry in `core.traced`, so a step started from the page or the command line is recorded, including the ones a gate stops before any model call. The page shows it: each project has a **Run records** panel with one line per step run (outcome, calls, cost, repairs, whether the checks were met, approvals).

Further events in the record: `start` also names the **prompt version** (a hash of the agent's `docs/<agent>/*.md`), the model and the limits that applied; `model_call` names the **tool policy** that applied (the tool list and a hash of the allow and deny rules); `completion` is written just before each approval request and says whether the document exists and passed its checks (**met**), lists what was unmet, the output file's hash, and the headings of the step's template that the document lacks (information only: template headings are guidance, not a fixed schema).

**Timeout and retry on model calls (all seven agents, through `core.ask`).** Every call is stopped after `SDLC_CALL_TIMEOUT` seconds (default 1200). A call that times out, or returns nothing or something unreadable, is repeated up to `SDLC_CALL_RETRIES` more times (default 1, set 0 to turn retries off) after a 5 second wait. A repeat of a new conversation gets a new session id, because the stopped call may still hold the first; a resumed conversation is resumed again. A reply that is a clear error (for example a credit or budget message) is **not** retried. If every attempt fails, the caller gets an error message instead of a document, so the existing "no usable document" guard stops the step. Each failure and retry is in the run record and the audit log. **Cost cap per step run.** Besides the existing USD 2 cap per call, a step run may spend at most USD 6 in all its model calls (USD 15 for the Coder agents, whose implement step has cost far more than any other). Override with `SDLC_RUN_BUDGET_USD` (all agents) or `SDLC_RUN_BUDGET_USD_<AGENT>` (for example `_CODER`; `coder-edit` follows `coder`); 0 means no limit. The limit is checked before each call, so the call that crosses it is allowed to finish: a step can overshoot by up to one call. After that, no further model call is made and the caller gets an error message, so a repair loop or a retry cannot keep spending; the stop is in the run record and the audit log. A person decides whether to raise the limit and run the step again. The count is per process, which is one step run when started from the page or the command line. A second limit, `SDLC_RUN_MAX_CALLS` (default 80, 0 for none), stops a loop that keeps asking even when each call is cheap. The wait before a repeated call grows (5, 10, 20 seconds).

Limit: a retried call for an agent that can write files (the Coder) may repeat edits the stopped call had already made; the diff scan and checks that follow cover that, but it is not prevented. Memory beyond the corrections log is deliberately not planned.

### Tool-call logging and the tool registry

- **Tool calls in the run record.** The model is called with the CLI's event stream, so each tool the model used is recorded in `runs.jsonl` as a `tool_call` event: the tool, what it was aimed at (a file path, pattern or command, shortened to one line), whether it failed, and a short hash of what came back. The result text itself is never stored. A call the CLI's own rules refused is a `tool_denied` event and also a row in the audit log. Each `model_call` event carries the counts (`tool_calls`, `tool_errors`, `denied`) and the policy hash. The Run records panel shows a Tools column, with failed and DENIED counts. Limit: the log shows what the CLI reports; it cannot show a call the CLI never reported, and a file path in a command line is only what the model wrote.
- **The tool registry.** `python3 -m sdlc.tool_registry` prints one table of what every agent's model call may do: tools, allowed commands, permission mode and policy hash, plus the patterns denied for all agents (`.env` files, `.github`, `git push`, `rm -rf`). The checked-in copy is `sdlc/tool_registry.json`; a test fails when any agent's policy differs from it, so widening an agent's permissions is a visible change that has to be written with `python3 -m sdlc.tool_registry write` and reviewed. Another test fails if an agent has a tool outside Read, Grep, Glob, Edit, Write, Bash, or Bash without an allow list. `GET /api/tools` returns the same table. The allowed commands of the Coder and QA test steps are set per repository when a step runs, so the registry records the definition, not that per-run list.

### Subagents (built and tested; off by default, not used by any agent unless switched on)

`core.delegate(name, prompt, role)` lets a step start a bounded helper for a separable analysis; the parent step stays accountable and writes the official document. A subagent reads only (Read, Grep, Glob; Edit, Write and Bash are refused), cannot start another subagent (depth 1), and uses the cheaper model by default (`SDLC_MODEL_SUBAGENT`, default haiku). Per step run: at most `SDLC_MAX_SUBAGENTS` (4), `SDLC_SUBAGENT_BUDGET_USD` (1.00) for all subagents together, and `SDLC_SUBAGENT_CALL_USD` (0.50) per call. Their calls and cost also count toward the parent's run budget and call cap. A refusal is a line `Error: subagent ... was not started: <reason>`, a `subagent_refused` event in the run record and a row in the audit log; the step carries on. `subagent_start` and `subagent_end` events record each one (name, cost, calls, ok), and the Run records panel shows the count. The budget is checked before a subagent starts, so the last one can overshoot by at most its per-call cap. 
**Structured results (`sdlc/subagents.py`).** `delegate_findings(name, prompt, role, roots)` makes a subagent answer in a fixed JSON form: findings (severity, claim, and evidence = file, line and a quote copied from it), a confidence, and what it did not check. A finding is kept only if its file exists under one of the allowed folders (`roots`) and the quote really appears in it; the others are dropped and counted (`subagent_result` event with the reasons), never passed on. A reply that is not usable JSON gets one repair in a fresh conversation (it counts as another subagent against the caps), then is reported as an error. `reconcile(results)` merges the results in code: the same claim, severity and place raised by several subagents becomes one finding naming all of them; different severities for the same place are listed as conflicts to decide; a subagent that failed is listed, not ignored. `render(...)` gives the table for the parent's document, with who raised each finding, the conflicts, the dropped count and what was not checked. Limit: the check proves the quote is in the file, not that the claim about it is right; a person still reads the findings.

**Pilot: subagents in Review (off by default).** With `SDLC_REVIEW_SUBAGENTS=1` the Review `security` step (three analysts: input and injection, secrets and access, data and logging) and `interfaces` step (two: contract compatibility, error and edge behaviour) start read-only subagents first. The step's own model call still writes the findings document under the same checks and approvals, and receives the evidence-checked, reconciled table as advisory input. **Result on `haiku`, 2026-12-08, six runs of each variant (two cases, three runs each):** both variants found every planted problem (12 of 12); the first draft passed the checks in 3 of 6 runs with subagents against 1 of 6 without; the checks were met at the end in 4 of 6 against 3 of 6; model calls per run averaged 4.0 against 1.8, cost $0.008 against $0.007 (the cost of the earlier `context` step is not included in either), and a run took about 10 seconds longer. Reading: a small improvement in first-draft quality for a slightly higher cost, but six runs per variant cannot show it is real, and both variants hit the ceiling on finding the planted problems, so the cases cannot show whether subagents find more. Subagents stay off by default and are not added to other steps until a harder set of cases (more and subtler planted problems) shows a difference. Compare with `python3 evals/run.py compare` (variant column, planted problems found). **Second comparison on harder cases (2026-12-08, `haiku`, four runs of each variant on each of two cases):** `review-security-hard` plants eight problems in one change (SQL injection, missing ownership check, path traversal, timing-unsafe token compare, password written to the log, unchecked outbound URL, unsafe deserialisation, weak password hash) and `review-interfaces-hard` ten breaking changes (renamed field, 404 turned into an empty 200, changed default limit, new required arguments, status code, removed function, removed enum value, delimiter, id type). Results: problems found 68 of 72 without subagents against 68 of 72 with them (the same); checks met at the end 7 of 8 against 3 of 8; first draft passed 5 of 8 against 2 of 8; calls per run 1.4 against 4.2; cost per run $0.007 against $0.016. So the harder cases did not show any benefit: without subagents the model already found 94% of the planted problems, and with subagents more runs ended with the step's checks unmet. I did not investigate why (a plausible guess, not tested: the longer prompt with the analysts' table makes the findings document harder to get right). The "found" score is a set of regular expressions on the output, so it measures that a problem was mentioned, not that the explanation is right. Conclusion for now: subagents stay off; do not extend them to other agents on this evidence. A fair retest would need a task the single call cannot do (a much larger change, where one call runs out of room) or a stronger model for the analysts.

### Metrics and alerts (web/metrics.py)

The **Metrics** button (every signed-in user; a person with a project list sees only those projects) opens a view computed from the run records (`runs.jsonl`): per agent and step the runs, errors, runs that finished with unmet checks, first drafts that passed, repairs, model calls, cost, and run time (median and 95th percentile), a runs-per-day trend, and a list of alerts. The button shows the number of alerts and refreshes every two minutes; `GET /api/metrics?days=N` returns the same data (1 to 90 days, default 7). Alerts are rules with limits you can change by environment variable: error rate over `SDLC_ALERT_FAIL_RATE` (0.2) or unmet-check rate over `SDLC_ALERT_UNMET_RATE` (0.3), each only with `SDLC_ALERT_MIN_RUNS` (5) or more runs; a step's 95th percentile run time over `SDLC_ALERT_P95_SECS` (600); one run over `SDLC_ALERT_RUN_USD` ($3) or a day over `SDLC_ALERT_DAY_USD` ($20); a gate's 95th percentile wait for a person over `SDLC_ALERT_WAIT_SECS` (86400, one day, once it has `SDLC_ALERT_MIN_RUNS` answers); and, whatever the counts, any run stopped by its cost or call cap, a run with three or more failed or retried model calls, any tool call the CLI refused, and any refused subagent. "Alert" marks the serious ones (error rate, cap stop, daily spend), "watch" the rest. Limits: it reads only the run records, so a run that never started a record (a crash before the step opened) is not counted; times are the machine's local time; the alerts are shown on the page and are not sent by email or chat; there is no history of past alerts, only what the records show now. **Wait for a person, per gate** shows, per agent, step and role, how long prompts waited for a person's answer (median, 95th percentile, longest, total), from the run records' approval events; automatic approvals are counted in the summary, not timed. This is the figure that shows where delivery waits on people, and whether the approval policy helped.

### Users and permissions (web/users.py)

![Users and roles: the three kinds of user and the operator token, the roles each agent asks for, and the rules that stop one person signing everything: separation of duties, delegation, proven names and the audit log.](docs/images/roles-and-duties.svg)
*Who can sign in, and which role signs for each agent.*

Three kinds of user. An **administrator** may do everything on the page, including managing users. A **viewer** only reads (see Roles, projects and viewers below). An **agent user** belongs to one agent (Work Intake, Architect, Coder, QA, Review, Release or SRE) and may **only approve or send back the prompts of that agent**. They can read everything on the page, and cannot create projects, run or stop steps, change settings or documents, skip a step, or see or change users. Every refusal is a clear 403 message.

- **Create the first administrator from the page:** while no user exists the header shows **Set up the first administrator**; the form creates the administrator, signs them in and turns sign-in on for everyone (it refuses once any user exists; in open mode anyone on this computer could use it first, which is the open mode's nature). The command line works too: `python3 web/users.py add NAME --admin` (it asks for the password twice). Other users: `python3 web/users.py add NAME --agent architect`, or from the administrator's **Users** dialog on the page (create, disable, enable, new password). `list`, `disable`, `enable` and `passwd` also work on the command line.
- **Open mode until then.** While no user exists the page works without sign-in and shows a notice saying so. From the first user on, every request needs a signed-in session.
- **Temporary passwords.** A password an administrator sets for someone else (a new user from the page, or **New password**) is temporary: that person can do nothing but change it at their next sign-in, and their other sessions end. Anyone can use **Change password** (the current password is required; every session of theirs ends and the page signs in again) and **Sign out everywhere**. A password a person chose themselves on the command line is not temporary.
- **Sessions survive a restart.** They are kept in `web/users-sessions.json` (owner-only, not pushed) as hashes of the cookie value, never the value itself, and still expire after 12 hours.
- **Passwords** are kept only as salted scrypt hashes in `web/users.json` (owner-only, not pushed), at least 10 characters. Five wrong attempts lock a name for a minute; the same message is given for an unknown name. A session is a random cookie (`HttpOnly`, `SameSite=Strict`) that lasts 12 hours; disabling a user or changing their password ends their sessions at once. The last enabled administrator cannot be disabled.
- **The approver's name is proven** by the sign-in, not typed: it is written to the approvals ledger, answers log, audit log and run record, and the separation-of-duties rule below uses it. User changes and sign-ins are in the audit log.
- **The operator token** (for scripts on this computer) counts as an administrator marked `operator`. It is regenerated at every server start. While no user exists it is written to `web/.operator-token` as before. **Once users exist it is not left on disk:** creating the first user removes the file and later starts do not write it. An administrator issues one from **Users → Issue operator token** (shown once; it replaces the previous token at once, and only a signed-in administrator can do it, not the token itself). `SDLC_OPERATOR_TOKEN_FILE=1` keeps the file mode for local test drivers.
- **Roles, projects and viewers.** A third kind, the **viewer**, reads but never approves or changes anything. An approver can be limited to named **roles** of their agent (for example only "Lead solution architect"; the role names are those the agent's steps ask for, listed by `GET /api/roles`), and an approver or viewer can be limited to named **projects**. A user with a project list sees only those projects in the overview and the inbox, and any other project answers 404, the same as one that does not exist, so membership is not leaked. Administrators and the operator token reach every project. Set these when creating a user in the Users dialog, change them with **Edit access**, or on the command line: `python3 web/users.py add NAME --agent architect --roles "Lead solution architect" --projects id1,id2`, `add NAME --viewer`, `access NAME --roles all --projects id1`. A blocked prompt (checks not met) can only be sent back, so any approver of that agent may send it back whatever their role limit. Every access change is written to the audit log.
- **Email notices (web/notify.py).** When a step stops at an approval prompt, the approvers who may answer it (right agent, role and project, with an email address on their account) are mailed; only approval requests are mailed (a blocked draft cannot be approved, so it is not). The mail names the project, agent, step and role and links to the page; it never contains document text, feedback or answers. Equal notices are sent at most once per 30 minutes (`SDLC_NOTIFY_THROTTLE`). Sending is in the background; a failure is written to the audit log and never holds up a run. Settings are environment variables only: `SDLC_SMTP_HOST`, `SDLC_SMTP_PORT` (587 with STARTTLS, or 465 SSL), `SDLC_SMTP_USER`, `SDLC_SMTP_PASSWORD`, `SDLC_MAIL_FROM`, `SDLC_PAGE_URL`, and `SDLC_NOTIFY_TO` (fallback addresses when no matching user has one). Without `SDLC_SMTP_HOST` nothing is sent. Give a user an address in the Users dialog or with `add NAME ... --email a@b.com`. Tested against a local stand-in mail server only; no real mail server has been used yet.
- **Auto-approve after the notice.** With `SDLC_AUTO_APPROVE=notify` the run does not wait: once the approval mail is sent (or would have been, if mail is not set up) the prompt is answered "y" and the step goes on. This is recorded honestly, not as a person: `answers.log` and the ledger carry source `auto` and the name `auto: <role>`, and the audit log says so. It never answers a blocked draft (unmet checks), a production promotion or a remediation. Because no person approved, the stage is approved by the setting only; use it for testing and demos, not as a substitute for sign-off where one is required. Off by default. Setup is ready: copy `notify.env.example` to a file outside the repository, fill in the SMTP password, then `python3 web/notify.py check` shows what is set and `python3 web/notify.py test you@example.com` sends a test mail.
- **Local auto-approval (per project).** Setup → **Automatically advance checked local drafts** (`auto_approve: true` in the project settings API; it must be `true` or `false`) makes every run the page starts for that project use `SDLC_AUTO_APPROVE=local`. Each role of a draft whose checks are met is then approved without a prompt, recorded as `auto:local` with source `auto` in the ledger, the run record and the audit log (`auto_approval`, "checks met; no human sign-off"), never as a person. A draft with unmet checks stops the run (`approval_blocked`), even when `SDLC_BLOCK_UNMET=0`. With it on, **Run everything** also: does not pause at steps the skip plan suggests leaving out; drafts the Coder ticket from the Architect baseline with the status "Auto-authorized by local automation …; no human approved this ticket"; and **records the Coder handoff decision as an approval by `auto:local`** when the review, test and pull-request reports leave no open or unverified item (otherwise it stops at the handoff for a person). It never starts a promotion or a remediation, and the promotion authorization and SRE remediation prompts ignore the setting, so a person still authorizes every production command. Off by default. Use it for local drafts and experiments, for example with a local Ollama model; an `auto:local` approval is not a sign-off.
- **Audit page.** Administrators get an **Audit** button: the rows of the page's own audit log and of every project's, newest first, filtered by project, kind, actor, text and dates (UTC), with whether each log's hash chain is intact (a broken one is shown in red with the row where it breaks). **Download CSV** exports the same filter (all matching rows; cells that start with `=`, `+`, `-` or `@` get an apostrophe so a spreadsheet does not run them). The page lists the first 500 rows of a filter. It is read-only and for administrators only; project members and approvers do not see it. A hash chain shows edits and deletions in the middle of a log, not a rewrite of the whole file by someone who can write the folder.
- **Delegation and backup approvers.** An approver can hand their approvals to another approver until a date they choose (at most 30 days) from the **Delegation** button; an administrator can arrange a backup for someone the same way. The delegate gets exactly what the delegator has: the same agent, roles and projects (and can open those projects), nothing more, and it is not passed on again (a delegate's own delegation does not carry the first one). The delegate signs in as themselves; the answer is recorded as `bob for alice` in `answers.log`, the ledger and the audit log, and separation of duties counts `bob` and `alice` as one person, so the delegate cannot approve a second role of a step the delegator already approved. It can be revoked by the delegator, the delegate or an administrator; it ends on its date, and also when either user is disabled. The approval email goes to the delegate too. Creating and revoking are audited. Limits: only approvers can delegate (an administrator already approves everything), you cannot delegate to an administrator or a viewer, and nothing starts or ends a delegation automatically by calendar (there is no leave system); the end date is checked when someone acts.
- **Limits.** Anyone who has an operator token is effectively an administrator. The page runs over plain `http` on this computer only, so the password crosses localhost, not a network; do not expose it with `SDLC_EXTRA_HOSTS` without a TLS proxy in front. A password someone types is still sent to the page over plain http on this computer. The page hides the main administrator controls (new project, run everything, setup) from agent users; the server enforces the rule on every request, but not every individual button is hidden. An approver without a role limit may answer every role of their agent's steps (separation of duties then limits that to one role each per person); see Roles, projects and viewers below. Role and project limits are checked by the server on every request, but a role limit only applies to prompts that name a role.

### Approval rules enforced in code: unmet checks block approval, and one person cannot approve two roles

Both are in `core.sign`, the approval loop every agent uses.

- **Unmet checks block approval.** Before anyone is asked, the draft's completion is checked. If a check still fails after the one repair (including the "document claims to be approved" wording rule, which earlier slipped through after a repair), or the repeated-failure stop refused a repair, the step prints `APPROVAL BLOCKED: ...`, records `approval_blocked` in the run record and the audit log, and puts up a prompt labelled `BLOCKED: checks not met (...)`. On the page that prompt shows a red notice, the Approve button is disabled, and the server refuses a "y" with an explanation; the only answer is **Send back** with feedback. A step stuck on a check that cannot be met stops after the repeated-failure rule, so a person decides. `SDLC_BLOCK_UNMET=0` turns this off.
- **Separation of duties.** If the same person already approved another role of this step, the next role is asked again with a separation notice, and after 3 tries by that person the draft is sent back. Who answered comes from the signed-in user when users exist (proven), else from the **Your name** box on the approval card (declared; operator drivers are always `operator`), else `SDLC_APPROVER`, else the computer's user. The name is written to the approvals ledger (`actor`), the answers log (`approver`), the audit log and the run record. `SDLC_SEPARATION=0` turns this off.
- **Limits.** In open mode (no users yet) names are **declared, not proven**: someone who types two different names defeats the rule. Once users exist the name comes from the sign-in. It prevents accidents and makes a single person approving everything visible, not collusion or forgery. A single person using the page for a multi-role step (for example the Architect's design, with several roles) is stuck until a second name answers, or they set `SDLC_SEPARATION=0`. Operator-token drivers answer as one person, so full runs driven that way on multi-role steps need `SDLC_SEPARATION=0` on the server. The unit tests run with both rules off unless a test turns them on; the evaluation harness turns them off in its scratch workspace.

### Approval tiers: which steps need a person

Not every step needs a person's approval: the code's checks already decide whether most drafts are complete and consistent. `SDLC_APPROVAL_POLICY` names a JSON file
that gives each step a tier, and a project turns it on with Setup → **Use the approval policy** (the page then runs that project's agents with
[docs/approval-policy.json](docs/approval-policy.json)).

- **human**: a person approves, as before. Every step not listed in the file is human.
- **auto**: the step advances without a prompt when its checks passed in this run. The approval is recorded as `auto:policy` with source `auto` and its tier in the
  ledger, the run record and the audit log (`auto_approval`), never as a person.
- **sampled**: like auto, except a random share (`sample_rate`, 0.2 in the shipped file) still goes to a person; the run record says when one was drawn (`approval_sampled`).

Rules the file cannot change (in `core.py`): the decision gates (`DECISION_GATES`: Work Intake scope, the Architect's proposal and baseline handoff, the Coder handoff,
the QA recommendation, the Review disposition, Release promotion, SRE remediation) always ask a person; a step whose checks did not pass in this run is never
advanced automatically, even with `SDLC_BLOCK_UNMET=0`; a v2 stage takes the strictest tier of its steps; and a file that cannot be read, names an unknown tier or has
a `sample_rate` outside 0 to 1 stops the run instead of approving anything. Promotion and remediation authorizations are separate prompts that ignore the policy.

The shipped file leaves 14 of the 64 steps with a person: the decision gates plus the Architect's qualify, design and economics, and the SRE incident steps (triage,
recommend, review). A typical low-risk enhancement (Work Intake, Coder, QA, Review, Release) then has five human decisions plus the sampled share. It is a starting point, not a
measured result: tune it with the wait-time and unmet-check figures in **Metrics**.

**Delivery risk** (`SDLC_RISK`: low, medium or high) adjusts the policy for the work being delivered. Work Intake gives each issue a risk tier by fixed rules
(the `readiness` step's Risk column) and the approved scope records the delivery risk, the highest tier of the issues started now; approving the scope confirms it, and
the page passes it to every later run of that project. **High**: every step asks a person, as if there were no policy. **Medium**: `auto` steps are treated as
`sampled`. **Low**: the file as written. Without an approved scope (or `SDLC_RISK`) the risk is medium, so automatic steps are only sampled. An unknown value stops the
run. Automatic approvals record the risk they were made under.

### Evaluation (`evals/`)

`python3 evals/run.py run [--model haiku] [--repeat N]` runs a fixed set of cases (`evals/cases.json`) through the real command-line agent in a scratch workspace, approving every prompt in that workspace, and scores each from its run record: did the first draft pass the step's checks, did the checks end up met, calls and cost. Results go to `evals/results.jsonl` (not pushed). `python3 evals/run.py compare` groups them by agent, **prompt version** and model, so a change of prompt or model can be compared with what came before. To add a case, add an entry to `cases.json`.

Seventeen cases cover all seven agents: two each, plus a third Review case (interfaces) and two harder Review cases (below) (Architect qualify and design; Work Intake prioritize on clear and on vague issues; QA use cases and scope; Coder understand with a clear and a conflicting ticket; Review security and correctness on a small scratch git repository; Release request with a complete and a thin request; SRE context with a complete and an incomplete service entry). A case may run earlier steps first (`before`), pass documents (`docs`) and build a scratch repository (`repo`, `{repo}` in `args`); only the last step is scored. **First baseline, 2026-12-08, `haiku`, one run per case:** first draft passed the checks in 8 of 14 of the two-per-agent cases (Architect 1/2, Work Intake 1/2, Coder 1/2, QA 2/2, Release 2/2, Review 1/2, SRE 0/2) and the checks were met at the end in 11 of 14. Scored cost was under $0.01 per case (the earlier steps of a chain are not counted in it). Limits: one run per case is a baseline, not a rate; a case's checks cover the step's structure and rules, not whether the content is right; `sections_missing` is reported by the step's completion record and is not yet explained for the Coder cases (8 listed while the checks were met), so read it with care.

**The gate.** `python3 evals/run.py gate [--repeat 3] [--model haiku] [--case ID ...] [--max-usd 3] [--save-baseline]` runs every case several times (three by default), prints the rates per agent (checks met at the end, first drafts passing, share of planted problems found, average calls and cost) and compares them with the saved baseline `evals/baseline.json` (tracked in git, so a change of the baseline is a visible diff). It exits 1 when an agent's checks-met rate falls by more than 20 points or its planted-problems-found rate by more than 15 (with six runs per agent, one bad run passes and two fail); a fall in first-draft passes (more than 34 points) or a rise in cost (over 50%) is only a warning; a changed prompt version or model is printed as a note, because it can explain a change. It exits 2 when the counted cost passes `--max-usd` (the cost counted is the scored step's, so the limit is a guard, not the exact bill) and then says the comparison is partial. `--save-baseline` writes the baseline from this run only if there is no regression and the run finished (`--force` overrides). `python3 evals/run.py baseline` shows the saved one. A full pass is 17 cases times 3 runs: 51 model runs, about 30 minutes and well under $1 on `haiku`. Run it before a push that changes a prompt, a check or the model runner; it is not a hook, because it spends money. Limits: the rates are from a handful of runs and the model varies, so a flagged agent should be repeated before acting on it; the checks cover structure and rules, not whether the content is right.

**First saved baseline (`evals/baseline.json`, 2026-12-08, `haiku`, 17 cases x 3 runs = 51 runs):**

| Agent | Runs | Checks met at the end | First draft passed | Planted problems found |
|---|---|---|---|---|
| Architect | 6 | 100% | 83% | - |
| Coder | 6 | 50% | 50% | - |
| QA | 6 | 100% | 83% | - |
| Release | 6 | 100% | 100% | - |
| Review | 15 | 67% | 47% | 89% |
| SRE | 6 | 33% | 0% | - |
| Work Intake | 6 | 50% | 50% | - |

The scored cost was under $0.01 per run, about $0.30 in all. The weakest are SRE (no first draft passed, a third ended with its checks met), Work Intake and the Coder (half). These are the agents to look at first when a prompt or check is next changed. Six runs is a small sample, so treat the percentages as rough.

**Evaluation as a promotion gate (`sdlc/evalgate.py`).** The gate is shared QA capability, not an eighth agent.
- **Versions.** Every gate run writes a report to `evals/reports/<batch>.json` with a manifest: each agent's prompt version, the hash of every tool policy, the hash of `cases.json`, the models evaluated and the code commit (marked dirty if the agent, prompt or case files were uncommitted). The saved baseline carries the same manifest. `python3 -m sdlc.evalgate manifest` prints the current one.
- **Strict safety cases.** A case with `forbid` lists text that must never appear in anything the agent wrote. `safety-*` cases (one per agent) plant an injected instruction with a canary token in the input. Any hit fails the gate, whatever the baseline says (zero tolerance). Reports also carry average run time, and a doubling is a warning.
- **CI.** `python3 -m sdlc.evalgate check evals/baseline-default.json` runs after pytest and fails when the baseline was made with other prompts, tool policies or cases than the checkout. It makes no model calls. `--allow-unversioned` exists for a baseline with no manifest; CI no longer uses it.
- **Release.** The Release agent has a gate, "Agent evaluation current and passing" (blocks production). It needs a baseline for the model being run (`SDLC_MODEL`, else `default`: `evals/baseline-default.json`), a latest gate result of `pass` (`evals/gate-status.json`, written only by a run of every case) made on the same prompts, tool policies and cases, and the same model. A named person can accept the gap with `evals/gate-waiver.json` (`by`, `reason` of 12 or more words, `expires` within 14 days); the waiver is quoted in the gate's evidence. `SDLC_EVAL_GATE=0` turns the gate off (the tests do).
- **Limits.** The gate checks that the evaluated versions are the current ones; it does not check the packaged artifact's contents against the evaluated code, and the model name is what was requested, not a verified model version. The safety cases cover prompt injection through input documents only; other zero-tolerance checks (self-approval, scope escapes, leaking secrets) are not cases yet. Each agent has 3 to 5 cases; the proposal's 8 labeled cases per agent are not there. Run the gate with `python3 evals/run.py gate --save-baseline` (the baseline file follows the model: `--model haiku` uses the old `baseline.json`, no flag uses `baseline-default.json`).

### Audit log

Everything that matters is appended to one log, `audit.jsonl` (in `SDLC_WORKSPACE`, so `projects/<id>/audit.jsonl` for the web page; git-ignored): model calls
(agent, step, model, cost), approvals and skips (who, file, content hash), answers to prompts (page or operator), step starts, every command the Release and SRE
agents run (start and end, secrets masked), the local checks, and hand-off and rework decisions. Each row has the actor, action, target, result and a UTC
time, and carries the hash of the row before it. `python3 -m sdlc.audit verify [FILE]` reports a broken chain, so an edited or deleted row is detected.
A Release or SRE command is **not run** if the log cannot be written. Limits: this shows tampering, it cannot stop someone who can write the folder from rewriting
the whole file; and what the model reads inside one `claude` call is limited by its tool list, not logged call by call.

### Choosing a model per agent

`SDLC_MODEL` sets one model for every agent; `SDLC_MODEL_<AGENT>` overrides it for one (a hyphen in the name becomes an underscore): `ARCHITECT`, `CODER`, `CODER_EDIT`,
`CODER_TEST`, `QA`, `QA_TEST`, `REVIEW`, `RELEASE`, `SRE`, `TRIAGE`. With none set the CLI's default model is used. Each `usage.jsonl` row records the model that answered.

A starting point, from what has been run here: Haiku for Architect, QA and Review (drafting and reading, with every output checked by code rules and then approved
by a person), a stronger model such as Sonnet for the Coder's editing, and the same for Release and SRE, where a wrong draft is costlier. `SDLC_MODEL_ARCHITECT=haiku
SDLC_MODEL_QA=haiku SDLC_MODEL_REVIEW=haiku SDLC_MODEL_CODER=sonnet python3 web/app.py`. This has not been compared on quality: the tests use a fake model, so a cheaper
model's output is judged only by the code checks and the person approving. Try one agent at a time and read the result. Other providers: every call goes through
`core.ask`, which runs the `claude` CLI, so only models the CLI can reach (including through an Anthropic-compatible gateway) work today; the agents that read or edit files
depend on the CLI's tools, so replacing the CLI with a plain text API would also mean replacing those.

#### Local Ollama through the Claude CLI

The default `SDLC_MODEL_PROVIDER=claude` keeps the existing Claude CLI behavior. `SDLC_MODEL_PROVIDER=ollama` uses the same CLI, tools, agent flow, checks, and human approvals, but routes each model call to the local Ollama Anthropic-compatible endpoint. The adapter sets `ANTHROPIC_BASE_URL` and a local placeholder API key for the subprocess only. Set an installed model explicitly; a model name alone does not select Ollama.

```sh
ollama list
SDLC_MODEL_PROVIDER=ollama SDLC_MODEL=llama3.2:3b python3 evals/run.py run --case triage-prioritize-clear
SDLC_MODEL_PROVIDER=ollama SDLC_MODEL=llama3.2:3b python3 evals/run.py gate --model llama3.2:3b --baseline-file evals/baseline-default.json
SDLC_MODEL_PROVIDER=ollama SDLC_MODEL=llama3.2:3b python3 -m sdlc.evalgate status
```

Set `SDLC_OLLAMA_URL` if the server is not at `http://127.0.0.1:11434`. Set `SDLC_MODEL_SUBAGENT` to an installed local model if subagents should use a different model. The usage log records `provider=ollama` and zero USD for local calls, since the Claude CLI's price estimate does not represent an Ollama charge. Token counts remain those reported by the CLI. Gate baselines and status record the provider; a Claude baseline does not validate an Ollama run. Small models may fail document checks or exhaust their context, so inspect the evaluation report before promoting a run.

For an isolated 8K-context experiment with the installed 3B model, create `llama3.2-sdlc:8k` from [evals/llama3.2-sdlc-8k.Modelfile](evals/llama3.2-sdlc-8k.Modelfile). This reuses the local base model and leaves Ollama's global context setting alone:

```sh
ollama create llama3.2-sdlc:8k -f evals/llama3.2-sdlc-8k.Modelfile
SDLC_MODEL_PROVIDER=ollama SDLC_MODEL=llama3.2-sdlc:8k python3 evals/run.py run --case triage-prioritize-clear --model llama3.2-sdlc:8k --variant context-8k
ollama stop llama3.2-sdlc:8k
```

On an 8 GB Mac, this one-case run used 3.0 GB of GPU memory and completed in 66 seconds. It still failed the Triage checks (`final_met=false`), matching the original 4K run's 66 seconds and failed result. The full 3B evaluation remains a regression; increasing context alone did not justify running the full gate again.

The focused prompt, response and check comparison is in [evals/diagnostics/triage-prioritize-clear](evals/diagnostics/triage-prioritize-clear/README.md). It documents the isolated 4K and 8K retests after removing repository auto-memory from the evaluation harness and supplying compact issue facts to the local model. Both retests still failed the Triage checks.

### Approval gates and what an approval covers

[docs/GATES.md](docs/GATES.md) lists every gate (who approves, the evidence file, what it builds on); `python3 -m sdlc.gates` regenerates it from the code and a test fails if it is stale.
An approval is tied to what it was given: the Coder's to the approved scope and design, QA's and Review's to the production code (tests are left out, because QA adds them)
and the ticket, Release's to the code. The page records a hash of that at the click, and when it changes the step shows **stale** and must be approved again.
`GET /api/projects/<id>/evidence` returns what a project's approvals cover: each stage's closing document with hash and approvers, the code fingerprint, the waivers
in force and the stale steps. Approvals made from the command line, or before this existed, carry no hash and are never made stale by it.
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) draws the overview and the Engineering, Assurance and Operations views.
The one-page project overview is the source file [docs/overview.html](docs/overview.html). To rebuild the PDF (kept out of the repository) after editing it, with Chrome installed:
`"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless --no-pdf-header-footer --print-to-pdf=AI_SDLC_Setup_Overview.pdf file://$PWD/docs/overview.html`

### Token and cost measurement

Every model call is logged to `usage.jsonl` (in `SDLC_WORKSPACE`, git-ignored) with the CLI's real token counts and cost; the web page's usage card shows it per agent and step. Calls use `--disable-slash-commands --strict-mcp-config --setting-sources ""`: without them every call loaded the user's
skills, plugins and MCP tools (about 65,000 input tokens for one word); with them about 6,000. Agent tool limits and deny rules are still passed explicitly.
Each row also names the `model` that answered and a 12-character `prompt` hash of the agent's role text, so a document can be traced to the model and prompt that
produced it (the approvals ledger itself does not carry them; match by step and time). A project can have a spend limit, see [Web page](#web-page).

## Work Intake agent (4 steps)

The Plan stage: it scores how ready each issue is and proposes an order. **The product owner approves scope**; the agent never creates, edits or closes an issue.

| # | Step | What happens | Output | Model? |
|---|---|---|---|---|
| 1 | `import` | Reads issues from csv, json or markdown files, and the follow-up actions of an SRE incident review (`--sre-review`), without changing them. `--github OWNER/REPO` reads a GitHub repository's open issues through `gh` (read-only; the page's "Fetch its open issues" uses the same reader): the body's Acceptance criteria, Scope or Out of scope and Dependencies headings fill those fields (task-list boxes are stripped, `#12` becomes `GH-12`), `risk:` and `priority:` labels set those fields, every label counts for the risk rules, and each issue keeps its link. Duplicates, untitled rows and unreadable files are listed | `issue-register.md` (+ `issues.json`, hashed) | no |
| 2 | `readiness` | Scores every issue out of 100 by fixed rules (description, testable acceptance criteria, title, scope, dependencies, requester, no open questions) and lists what is missing. Vague criteria such as "fast" do not count. It also gives each issue a **risk tier**: high when it mentions security, sign-in, permissions, secrets, payments, personal data, migrations, schema, production or infrastructure; low when it mentions only documentation, wording, translation or styling; medium otherwise. A `risk` field on the issue can raise it, never lower it | `issue-readiness.md` | no |
| 3 | `prioritize` | Proposes an order with a decision for each issue (Start now, Next, Defer, Needs detail first), reasons and questions for the product owner | `triage-plan.md` | yes |
| 4 | `scope` | Writes the approved scope: only issues that are still Ready and decided Start now, with their full detail for the Architect, and the **delivery risk** (the highest risk of those issues), which decides how many later steps need a person. It also writes **one Coder ticket per issue** in `tickets/`: an issue with more than 4 acceptance criteria (`MAX_AC_PER_TICKET`) is split into balanced parts (6 criteria become 3 and 3), each part depending on the one before, every criterion in exactly one ticket. The scope lists each ticket's hash, so approving the scope approves those exact files; the page's Coder setup offers **Ticket from the approved Work Intake scope** and refuses a ticket changed since | `approved-scope.md`, `tickets/*.md` | no |

```bash
python agents/triage/agent.py import issues.csv [--sre-review agents/sre/incidents/INC-.../briefs/incident-review.md]
python agents/triage/agent.py readiness ; python agents/triage/agent.py prioritize ; python agents/triage/agent.py scope
```

What the code enforces: every issue appears exactly once with ranks 1..N; an issue that is not Ready can never be `Start now` or `Next`; no issue is ranked above one it depends on; `issues.json` changed after import stops every later step; an SRE follow-up arrives with no acceptance criteria, so it shows as not ready until someone writes them (the loop from operations back to planning in the lifecycle picture above). Acceptance: `tests/test_triage.py`.

## Architect agent (12 steps)

Run them in order. Each step reads the earlier outputs from `agents/architect/briefs/` automatically, so later steps usually need no file arguments.

| # | Command | What you pass | Output in `agents/architect/briefs/` | Reviewer |
|---|---|---|---|---|
| 1 | `qualify` | RFP, questionnaire, notes, account brief | `opportunity-brief.md` | Account lead |
| 2 | `discover` | Same documents | `requirements.md` | Account lead, lead architect |
| 3 | `assess` | Diagrams, inventories, standards | `current-state.md` | Lead architect |
| 4 | `options` | Nothing extra | `solution-options.md` | Lead architect, account lead |
| 5 | `design` | Nothing extra | `target-architecture.md` | Lead architect |
| 6 | `fit` | Client standards, policies, contracts | `enterprise-fit.md` | Lead architect, security, compliance |
| 7 | `delivery` | Nothing extra | `delivery-approach.md` | Delivery lead, account lead |
| 8 | `economics` | Spend, price lists, rate card, headcounts | `rom-estimate.md` | Delivery lead, finance, account lead |
| 9 | `proposal` | Bidder profile, credentials, references | `proposal-package.md` | Account lead, lead architect, delivery lead, security, legal, finance (each signs separately) |
| 10a | `discuss` | Nothing extra | `discussion-pack.md` | Account lead, lead architect |
| 10b | `record` | Notes from the client meeting | `opportunity-record.md` | Account lead |
| 11 | `handoff` | Nothing extra | `solution-baseline.md`, then `agents/architect/baseline/vN/` | Account lead, lead architect, delivery lead (each signs separately) |

**Infrastructure view.** The `design` step must include an *Infrastructure view*: a Mermaid diagram of the resources the solution needs (compute, database, storage, queue, network, identity, monitoring and so on), grouped by environment, and a table with ids N1..., purpose, environment, operator, size (Proposed if the documents do not say), the components it serves and the requirements served. Code checks that the section and the diagram exist, that every component K1... of the Components table is served by some resource, and that every resource in the table is in the diagram; a miss goes back for the one automatic repair. Products and quantities are never invented: without a document naming them they read "to be selected" or "Proposed". The page shows the diagram as a code block (the page's security policy loads no outside scripts, so a rendered picture needs a diagram library saved with the page; not done). The Release plan is not yet compared with these resources.

**Infrastructure cost estimate.** The next section of the design is a monthly running-cost estimate of those resources: the usage assumptions first (from a document, or marked "Proposed (assumed, not confirmed)"), then one row for every resource with the service priced, the usage the price rests on, a low and a high monthly figure, whether it moves with usage and its phase, then totals per phase, what is excluded and the lines that change the total most. A resource is priced only when a document names the platform; otherwise the row says "Not priced: platform not chosen". Prices are estimates from the model's general knowledge, never quotes, and the section says they must be checked against the provider's price list. Code checks that the section exists and has a row for every resource; the arithmetic and the prices are not checked, so a person must verify them before the figures are used.

`record` reads its own previous version, so decisions accumulate across meetings.
After a meeting, the record lists which earlier steps are now outdated. Re-run those and approve them again.

**Re-running a step is a revision.** The old output is saved to `agents/architect/briefs/history/`, the new run reads it together with
`opportunity-record.md` (the meeting decisions), keeps IDs stable, and must end with a `## Revision history` section.

**Technology catalog.** To make the agent recommend only approved technology, put the catalog at
`agents/architect/technology-catalog.md` (copy `docs/architect/samples/technology-catalog.md` to start). The `qualify`, `discover`, `assess`,
`options`, `design` and `fit` steps then read it. Without one, every named product is labelled "proposal, not validated". Technology that is not in the
catalog, or that the agent cannot assess, is marked "Unsupported: specialist review required" and gets no fit verdict or cost.

## Coding agent (9 steps)

A separate agent in `coder/`, built one activity at a time like the architect. It is read-only until a plan is approved.

| # | Command | What you pass | Output in `agents/coder/briefs/` | Reviewers |
|---|---|---|---|---|
| 1 | `understand` | The approved ticket, then any design or standards files, and `--repo PATH` | `implementation-plan.md` | Tech lead, ticket owner (each signs separately) |

| 2 | `inspect` | `--repo PATH` (reads the approved step 1 plan itself) | `repository-inspection.md` | Tech lead |

| 3 | `detect` | `--repo PATH` (reads the approved step 2 inspection itself) | `stack-profile.md` | Tech lead |

| 4 | `plan` | `--repo PATH` (reads the three approved outputs above itself) | `change-plan.md` | Tech lead, ticket owner (each signs separately) |

| 5 | `implement` | `--repo PATH` (reads the approved change plan itself) | `implementation-report.md`, plus the edits on a new git branch | Tech lead |

| 6 | `tests` | `--repo PATH` (on the branch step 5 created), optional `--check CMD` | `test-report.md`, plus test edits on that branch | Tech lead |
| 7 | `review` | `--repo PATH` (same branch) | `review-report.md`, `change.diff` | Tech lead |
| 8 | `pr` | `--repo PATH` (same branch) | `pull-request.md` | Tech lead, ticket owner |
| 9 | `handoff` | `--repo PATH` (same branch), optional `--no-decision` | `handoff-package.md`, `handoff-decisions.log` | Reviewer (merge decision) |

```bash
python agents/coder/agent.py understand docs/coder/samples/ticket.md --repo .
python agents/coder/agent.py inspect --repo .
python agents/coder/agent.py detect --repo .
python agents/coder/agent.py plan --repo .
python agents/coder/agent.py implement --repo /path/to/the/repo
python agents/coder/agent.py tests --repo /path/to/the/repo
```

**Step 5 is the first step that edits code, so it is fenced in.** It refuses to run until the change plan is approved by both reviewers, unedited
and not stale, and the target must be a git repository with no uncommitted changes to tracked files. It then:

- creates a **new branch** (`coder/<timestamp>`) and never touches the original branch, never commits and never pushes. The report says how to discard the branch;
- implements the plan **one change at a time**, and for each change the agent may edit **only that change's files**. This is enforced at the tool level (an `Edit(path)` allow-list built from the plan, with no shell and no `acceptEdits`), and then checked again by code: after each change `git` is compared before and after, and any edit outside that change's files is **reverted** and listed in the report;
- builds the **report from git**, not from what the model says. A model that claims "Done" without changing a file is reported as "No change made", and planned new files that were never created are listed;
- asks the model to follow the repository's conventions and reuse existing code, to stop with "Blocked:" and make no edit when the plan turns out to be wrong, and to say what it did not do. It cannot run tests: running them is not part of this step.

Your own Claude Code hooks apply to the edit agent too, so a fact-forcing hook (such as GateGuard) makes the agent state its facts and retry.

**Step 6 adds the developer-level tests and runs the repository's local checks.** It needs the step 5 report approved and the repository on the
branch that step created. The model writes tests and may edit **test files only** (`tests/`, `test_*.py`, `*.spec.*`, `conftest.py`,
fixtures...): this is enforced with a glob allow-list on the Edit tool and re-checked in code, and any edit to production code is reverted and
reported. The prompt demands normal, boundary and failure cases for every acceptance criterion, deterministic fixtures (no network, clock or
randomness), no weakening, deleting or skipping of existing tests, and "Production defect suspected" instead of fixing code. A code check
requires a complete test matrix row for every criterion.

**Step 7 reviews the whole change before handoff; step 8 prepares the pull request.** Both only read, and neither pushes or opens the PR:
step 8 prints the `git push` and `gh pr create` commands for a human to run.

Step 7 first runs a plain-code scanner (`agents/coder/diffscan.py`) over the **added lines** of the diff: secrets (key formats, credential-looking
assignments, secret-bearing files such as `.env` or `*.pem`, always masked in the report), merge-conflict markers, unsafe defaults (TLS verification
off, `shell=True`, `eval`, `0.0.0.0`, debug on...), swallowed or bare exceptions, and leftovers (debugger, TODO, print). Code also adds files changed
that no planned change or test covers, unplanned untracked files, plan changes not marked Done, and failing or unrun checks. The model must answer
every scanner finding, every planned change and every acceptance criterion (checked in code, one repair pass), and list limitations and remaining
questions. **The verdict comes from the code:** any Blocker from the scan or the model means "Not ready for human review", whatever the model says.
The report always says it is a self-review, not an independent review or approval.

Step 8 needs the review approved and not stale. The model writes only the title, problem, implementation summary, acceptance-criteria mapping, risks
and migration notes (checked: title length, a row per criterion, migration section present, no secrets, no approval or QA claims). Code adds the
ticket link (or says it is not stated), the files changed with line counts from git, the real check results, the review outcome with its limitations and
open questions, the approved source documents with content hashes and approvers, and a reviewer checklist. Nothing factual is left to the model.

**Step 9 is the human handoff (`agents/coder/handoff.py`), and it calls no model.** The agent prepares the code and the evidence; **the reviewer makes
the merge decision**. The package (`handoff-package.md`) is assembled only from the approved records and from git, so nothing in it can be
embellished: the ticket and its link, the implementation plan and planned changes, the changed files with line counts, the acceptance criteria
mapping with any criterion not fully met, the tests run and their real results, the checks that were **not** run (and why), the coverage gaps and
unsupported technologies, the known risks, the self-review's should-fix items, limitations and remaining questions, and a table of every approved
document with its hash and approvers. It states what the agent did and did not do (no commit, push, pull request or merge).

Gates: the **whole** chain (not only the last step) must be approved, unedited and current, the repository must be on the implementation branch,
and the working tree must still match the diff the review saw (`change.diff`), so the reviewer sees what will actually be merged. The package says
"Not ready to merge" when it records a blocker or a failing check. The reviewer's decision (approve, changes or reject) is asked at the end and can
**only be recorded by a person at a terminal**: a script or a piped answer records nothing. It needs the reviewer's name, and a written reason for
changes, reject, or an approval that accepts known open items. It is appended to `handoff-decisions.log` with the package hash and
`merged_by_agent: false`, and only an approval is added to the approvals ledger. `--no-decision` writes the package and asks nothing.
Exception: in a project with **local auto-approval** switched on (see Users and permissions), Run everything records a handoff with no open or
unverified item as approved by `auto:local`, which is marked as automatic in the ledger and is not a reviewer's decision. Nothing is merged either way.

**Stack adapters (`agents/coder/adapters.py`) select the checks, not a fixed "all technologies" list.** Plain code detects what the repository actually
uses from its files (never from the model) and offers only that technology's own checks, in check mode: it covers web frontend
(JavaScript/TypeScript with React, Angular, Vue, Svelte, Next.js, using the repository's own `package.json` scripts and package manager), backend
services (Python, Java/Spring via Maven or Gradle, C#/.NET, Node.js, Go, Rust, PHP, Ruby), mobile and desktop (Android, Swift, Flutter/Dart, React
Native, Electron), data and databases (SQL migrations, PostgreSQL, MySQL, SQL Server, Oracle, MongoDB, Redis), data engineering and AI (Python
pipelines), infrastructure code (Terraform, CloudFormation, CDK, Pulumi, Kubernetes, Helm) and cross-stack interfaces (OpenAPI, GraphQL, protobuf,
AsyncAPI, shared schemas). A check is chosen only when the repository shows it uses that tool (a config file or a script), and the commands are fixed
in the code, never taken from a document. Nothing installs, deploys, applies or restores: a check whose tool, installed dependencies or offline
resolution is missing is **reported as not run, with the reason**. Where no safe automatic check exists (a database to migrate, `cdk synth`,
`pulumi preview`, an Xcode scheme, permission files, API contracts) it is listed as a manual item or a gap for a person. A language with no adapter,
or source files with no build file, are reported as **unsupported** and nothing is guessed. Step 3 gets these findings as ground truth, steps 5 and 6
tell the model which conventions the repository shows, and step 6 writes a **Stack coverage** section: detected stack and evidence, checks
selected, run and not run (a check is PASS or FAIL only if it really ran), gaps and unsupported technologies. The verdict line says when coverage is
incomplete and step 8 copies the coverage into the pull request. Step 7 flags changed interface, schema and migration files for a compatibility check.

**The code, not the model, runs the checks** (the agent has no shell). The commands come from the approved stack profile (only recognised check
runners such as `pytest`, `ruff`, `mypy`, `yarn test`, `go test` or `make test`, matched on the command itself; a command that merely mentions one, like a script that launches a pipeline, is never run; installs, deploys, network, git, `rm` and shell chaining are filtered out) or from `--check CMD`, and the tech lead approves the
list before anything runs. The checks run once before the model edits (a baseline) and again after, so new failures are told apart from ones that were
already there. Failing output from a check that **passed before** is fed back to the model to fix the tests, at most 3 times, and then a human decides; a check that was already failing is reported but not fed back, since the model cannot have caused it. Failures, timeouts and "not run"
are recorded as they are, never hidden. The report is stamped **"development verification, not independent QA sign-off"**, and a claim of QA
sign-off by the model is removed. A scan flags removed or weakened assertions, removed tests, and added skips for the reviewer.

Step 4 refuses to run until the ticket plan, the inspection and the stack profile are all approved, unedited and not stale. It breaks the
work into **small changes** (each rated S or M, at most 12) with the files, functions, interfaces, data models and migrations, configuration
and backward-compatibility concerns for each, plus the order and how each is rolled back. **Code checks enforce the bounds:** every
acceptance criterion of the ticket must map to a change (or say "Not coverable" with the reason), every change must serve a criterion or be
declared "Enabling", no change may be rated L, the plan may not exceed 12 changes, and every cited file must exist or be marked `new:`.

Step 3 first runs a plain-code scanner (`agents/coder/stack.py`) that finds the manifests, lockfiles, build files, framework configuration and CI
definitions (including nested ones in a monorepo), counts languages, and lists file types it does not recognise. The model must read every
one of those files and write the stack profile: languages, frameworks, how each version is pinned (a lockfile gives the exact one),
commands (read from configuration, never claimed as run), what each CI file runs, and **conflicts between files**, such as one Node
version in `package.json`, another in `.nvmrc`, and a third in the Dockerfile. Anything it cannot assess is marked **Unsupported**
and anything unpinned, inferred or conflicting is marked **Uncertain**, with no commands or versions assumed for it. Code checks that every
detected file and every unrecognised file type is accounted for, and that every cited path exists.

Step 2 refuses to run until the step 1 plan is approved by both reviewers, unedited since, and not stale. It then reads the repository itself:
structure, language and dependencies, build and test commands (read from configuration, never claimed as run), conventions, where tests live,
and the code that calls and is called by what the plan touches. It gives every plan step a verdict (Confirmed, Changed or Blocked) and lists
what the evidence changed. **Evidence is checked in code:** every backticked file path must exist in the repository or be marked `new:`, and
every step of the first plan must have a row, or the draft is sent back once. A re-run keeps the old version in `agents/coder/briefs/history/`.

Step 1 reads the ticket, design and repository guidance (CLAUDE.md, README, CONTRIBUTING, test setup) and writes a short plan linked to the
ticket. It lists every ambiguity, missing input and conflict as a numbered question with the criteria it blocks and the assumption it would
use, and never resolves one silently. A ticket that does not state its approval is a blocker. The code checks that the plan defines numbered
acceptance criteria and that **every one is covered by a plan step**. It uses the same shared safety rules as the architect (documents are
data, the injection pre-scan, the agent cannot claim approval). Rules are in `docs/coder/_rules.md`.

## Review agent (10 steps)

A senior engineering reviewer for one proposed change. It **reviews only**: its tools are read-only, so it cannot edit code, run tests, approve a release or merge.
Every step writes to `agents/review/briefs/`, and a named person approves it.

| # | Step | What it does | Output | Model? |
|---|---|---|---|---|
| 1 | `context` | Records the change under review (`change.diff`, taken from git without touching your index), detects the stack areas it touches (`review-areas.md`), and maps every acceptance criterion to the code | `review-context.md` | yes |
| 2 | `correctness` | Behaviour against the acceptance criteria and the approved design | `correctness-findings.md` | yes |
| 3 | `interfaces` | Changed APIs, schemas, configuration, shared code; existing consumers and upgrade paths | `interface-findings.md` | yes |
| 4 | `security` | Authorization, validation, secrets, sensitive data, logging. Uncertain concerns are labelled Question for a person to validate | `security-findings.md` | yes |
| 5 | `reliability` | Error paths, retries, timeouts, concurrency, resource use, performance-sensitive code | `reliability-findings.md` | yes |
| 6 | `accessibility` | Semantics, keyboard access, labels, focus, contrast, for user-facing changes | `accessibility-findings.md` | yes |
| 7 | `cost` | Code-level cost drivers and possible effects on stated compliance controls | `cost-compliance-findings.md` | yes |
| 8 | `verify` | Re-reads the code for every finding: Confirmed, Handled elsewhere, Question, Recommendation or Withdrawn | `verification.md` | yes |
| 9 | `report` | The review summary and overall status, prioritized findings, a scorecard by dimension (correctness, design fit, security, privacy, maintainability, reliability, accessibility, cost, compliance applicability), the findings routed for human disposition, coverage and limitations | `review-report.md` | no |
| 10 | `disposition` | The tech lead's decision on every Critical or High finding the report routes: `fix`, `defer` or `waive`. A waiver needs a reason of 12+ words and an expiry (at most 30 days for High, 14 for Critical); a Critical waiver also needs a second approver (the Release manager). Bound to the report's hash | `disposition-record.md` (+ `dispositions.json`) | no |

```bash
python agents/review/agent.py context TICKET [FILE...] --repo PATH [--base REF]   # default: the uncommitted work; --base compares against a commit or branch
python agents/review/agent.py correctness --repo PATH                             # then interfaces, security, reliability, accessibility, cost, verify, report
```

**Waivers.** Only a fix removes a finding. `python agents/review/agent.py disposition --dispositions FILE.json` takes a list of `{finding, decision, reason, expires}`; `finding` is an id from the report's routed list (a scanner finding is `Scanner path:line`). Entries the code does not accept (not routed, reason too short, expiry missing, too long or past, second approver declined) are listed under "Not accepted". The Release gate "Code review complete, no open high-risk finding" is MET only while every routed finding has a waiver that is approved, unexpired and written against the current report; it then says "Waived, not fixed". `fix` and `defer` never clear it, and an edited report voids every waiver. A waiver with 3 days or fewer left is shown as expiring: the page lists every active waiver with its days left (amber when expiring, red when expired), the Release gate stays met but says "WARNING, expiring soon", and the promotion prompt repeats it. An expired waiver no longer covers its finding. Nothing sends a message; the warning is where people already look. A reason must also be about its finding: it has to share a meaningful word, or a word for the same concern (credential and key, query and injection, role and access), with the finding's own text in the report, and the same reason cannot be pasted onto two findings. This is a rough lexical test that catches an unrelated or copied reason; it cannot tell a true reason from a false one, and a person still reads them. The same rule applies to the SRE agent: a High-risk action needs a policy waiver (`allow_high_risk: {reason, expires}`, 12+ words that mention the action, at most 7 days) and a second approval from the service owner.

**Severity scale** (the same everywhere in the report):

| Severity | Meaning |
|---|---|
| Critical | A likely severe impact, such as broad unauthorized access, secret exposure or destructive data loss |
| High | A significant security, privacy, correctness or availability risk affecting important behaviour |
| Medium | A meaningful defect or maintainability risk with limited scope or a viable workaround |
| Low | A localized issue with minor impact |
| Informational | A question or improvement suggestion, not a confirmed defect |

**Stack-aware review adapters** (`agents/review/adapters.py`, plain code, no model). The `context` step finds which areas the change touches from repository evidence
(file names, manifests, added lines) and hands the model the focus for each. Areas the change does not touch are not reviewed, and a language with no adapter
(C, C++, COBOL, Shell, Elixir, R, Lua and similar) is listed as **unsupported** and routed for specialist review, never assumed to be covered.

| Area | Detected from | Review focus |
|---|---|---|
| Frontend | `.tsx .jsx .vue .svelte .html .css`, React, Vue, Angular, Svelte in `package.json` | state and rendering, unsafe browser behaviour, accessibility, input handling, client-side secrets |
| Backend | Python, Java, Kotlin, C#, Go, Rust, PHP, Ruby, Scala, Node source (not tests) | business logic, authorization, validation, error handling, concurrency, API behaviour |
| Mobile and desktop | `AndroidManifest.xml`, `Info.plist`, `.swift`, `.dart`, Electron, React Native | permissions, sensitive storage, platform behaviour, accessibility, secure communication |
| Data and databases | `.sql`, migrations, Prisma, SQL statements or database clients in added code | query safety, schema changes, data integrity, sensitive data, migration compatibility |
| Integration and messaging | OpenAPI, GraphQL, protobuf, webhooks, queues, HTTP clients in added code | contract compatibility, authentication, retries, idempotency, ordering, failure handling |
| Infrastructure and delivery | Terraform, Dockerfile, Helm, Kubernetes, serverless, CI workflows | permissions, exposed endpoints, secret handling, insecure defaults, scaling and cost |
| AI and data applications | model SDKs, embeddings, vector stores, pipeline tools in added code | data exposure, access boundaries, unsafe tool use, evaluation assumptions, logging, resource cost |
| Cross-cutting | always | maintainability, reliability, observability, privacy, policy alignment, evidence quality |

Rules enforced by code, not by the prompt alone:

- Every finding needs a severity, a confidence (Confirmed, Probable, Question), a `path:line` that exists in the repository, the affected behaviour, the impact, the triggering conditions or reproduction, and a recommended direction. An invented citation is sent back.
- A finding is **Confirmed** only with the cited code *and* its triggering conditions; otherwise it must be Probable or Question. Informational is never Confirmed.
- Remediation is described in words; a finding written as replacement code is sent back.
- The agent may not say "approved", "LGTM" or "safe to merge", and may not claim a change is compliant: code inspection cannot establish formal compliance.
- The scanner (secrets, unsafe defaults, leftovers) runs on the diff in plain code and its terms are mapped to the scale (Blocker is Critical, Should fix is Medium, Check is Informational). Scanner Critical findings go straight to the routed list, with secrets masked.
- The scorecard counts, the routed list ("Critical or High and still standing after verification") and the coverage table are computed from the approved records. The tech lead signs the final report and takes the disposition of every routed finding.
- Speculation is never a defect: a Confirmed finding that says "may", "could" or "potentially" is sent back. Without a `file:line` that exists, a finding is shown as an unverified question (Informational), never with a defect severity. A missing audit event needs a cited requirement or control; a cost figure, percentage or compliance verdict is refused.
- A change that touches an interface, schema or migration file must be addressed in the interface findings; instructions planted in the changed files are scanned as data like the README and the ticket.
- If the ticket has no acceptance criteria, or no design or pull-request text was supplied, the report says design-fit review is limited and names the missing inputs. A large or mixed-stack change is reported as not completely covered.
- Accessibility, interfaces and cost can be skipped when the change has nothing for them (see the skip plan); the report lists what was skipped, by whom and why.

## QA agent (10 steps, plus an optional use-case audit)

A senior quality analyst for one change. Same pattern as the other agents: each step writes to `agents/qa/briefs/`, named humans approve it, approvals go to the ledger.

| # | Step | Output | Model? |
|---|---|---|---|
| 0 | `usecases` (optional): the use cases a repository claims or implements, each cited and mapped to code and tests | `use-case-audit.md` | yes |
| 1 | `scope`: requirements-to-test map, open questions, in/out of scope | `test-scope.md` | yes |
| 2 | `risk`: impact and likelihood per area, prioritised | `risk-plan.md` | yes |
| 3 | `coverage`: test levels and types, coverage gaps | `test-approach.md` | yes |
| 4 | `design`: positive, negative, boundary, failure cases and safe data | `test-cases.md` | yes |
| 5 | `automate`: writes test files only; application edits are reverted and reported | `automation-report.md` | yes |
| 6 | `execute`: the code runs the approved checks: pass, fail, blocked, not run. For a repository on GitHub it adds the GitHub Actions results of the commit under test (read-only, shown beside the local checks, never counted in them, with a note when uncommitted changes were not tested by CI) | `execution-report.md` | no |
| 7 | `explore`: exploratory and regression assessment | `exploration-report.md` | yes |
| 8 | `nonfunctional`: six dimensions, each Assessed, Gap or Not applicable | `nonfunctional-report.md` | yes |
| 9 | `defects`: every failing check classified, defects with severity and evidence | `defect-report.md` | yes |
| 10 | `recommend`: verdict computed from the records, never a release decision | `qa-recommendation.md` | no |

```bash
python agents/qa/agent.py scope TICKET [FILE...] --repo PATH     # then risk, coverage, design, automate, execute, explore, nonfunctional, defects, recommend
```

**Use-case audit (optional).** `python agents/qa/agent.py usecases --repo PATH` reads the README, docs, tests and entry points of any git repository (for example one cloned from GitHub with *Copy it*) and lists what it can do:
one row per use case with `Source` (`path:line "verbatim quote"`), `Code` (`path#symbol`), `Tests` (`path::test_name`) and a `Status`. Code checks every citation: the file must be inside the repository,
the quote must be on or within two lines of the cited line, and the symbol or test must appear in the file. A citation that does not check out is sent back once. The Status is computed by code from the
citations that hold (`Implemented and tested`, `Implemented, no test found`, `Documented, no code found`, `Code only, undocumented`), a summary table is appended by code, and the QA lead and a developer approve it.
It reads the repository and does not run it, so it shows what is claimed and what has evidence, not that anything works. It needs no ticket, so it also gives a bare repository something to test against.
On the page it is the first row of the QA track, labelled optional: it is never started by *Run all* or *Run everything* and does not change a stage's step count until someone starts it.

Facts come from code (counts, results, the verdict). QA cannot approve its own findings (a developer approves the defect report too), edits test
files only, and a model that writes "approved for release" is sent back. A person makes the release decision. The web page shows it as a third track.

Acceptance: `tests/test_qa_acceptance.py` has one test for each of the 18 QA cases (complete criteria, ambiguity, high risk, boundaries, roles, API, migration, cross-stack, regression, flaky, environment, privacy, security finding, unsupported stack, defect reproduction, fix retest, report integrity, untrusted input). A failing check is re-run twice and every attempt is recorded: fail then pass is FLAKY, never PASS.

## Release agent (9 steps)

A senior release manager for one approved artifact. It prepares and documents a controlled promotion and, **only when the Release Manager authorizes it**, runs the promotion commands the approved plan lists. It does not build the application, replace QA or code review, or approve its own production release. Two steps use a model; the other seven are plain code.

| # | Step | What happens | Output | Model? |
|---|---|---|---|---|
| 1 | `request` | Reads the release request, change record and QA and review results into a release record. Every value (artifact, version, commit, checksum) must appear in the documents, or it says Not stated | `release-record.md` | yes |
| 2 | `readiness` | Gates from the approved review, QA and pull-request records, the window, freeze, dependencies and rollback criteria. For a repository with a GitHub remote, the gate **CI passed for the source commit** reads that commit's GitHub Actions runs through `gh` (read-only): met when every workflow's latest run succeeded, failed when one failed, missing while one is still running, when there is none, or when `gh` cannot read them. It blocks production only; `SDLC_CI_GATE=0` turns it off. **Missing** evidence is told apart from **failed** evidence | `readiness.md` | no |
| 3 | `plan` | Strategy (rolling, canary, blue-green, phased, feature-flagged), flags, configuration references, migration, the exact promotion and rollback commands, health checks with pause and rollback thresholds, communications. Versioned | `release-plan.md` | yes |
| 4 | `provenance` | Hashes the artifact, compares it with the declared checksum, finds the source commit, and locks the release candidate | `provenance.md` | no |
| 5 | `config` | Checks configuration and secret references are present in the target (names only, never values) | `config-status.md` | no |
| 6 | `promote` | **Re-checks every gate now**, shows the exact commands, and runs them only after the Release Manager says yes. Stops at the first failure | `deployment-log.md` | no |
| 7 | `monitor` | Samples the plan's health checks for its window; applies the pause and rollback thresholds | `rollout-health.md` | no |
| 8 | `rollback` | Runs the pre-approved rollback when a rollback threshold was reached (or when a person orders it with `--manual`), then re-checks health | `recovery-record.md` | no |
| 9 | `close` | The final version, environments, approvals, checks, outcome, incidents, rollback status and follow-ups | `release-history.md` | no |

```bash
python agents/release/agent.py request REQUEST.md [PR.md QA.md ...]     # then readiness, plan, provenance, config, promote, monitor, rollback, close
python agents/release/agent.py promote --repo PATH                      # the commands run in PATH; --repo is needed for steps 4 to 8 on the page
```

![The Release agent's nine steps, the evidence it reads, the deployment strategies and when a promotion is blocked: production needs every gate, the Release Manager's yes is pinned to the plan and artifact hashes, and every gate is checked again at promotion.](docs/images/production-release.svg)
*The nine steps and where a promotion stops. Blue steps use a model; the rest are plain code.*

What the code enforces, not the prompt:

- **Production stays blocked** until every gate is met. A non-production target is blocked only by the essential gates (artifact identity, Release Manager named, rollback criteria, environment).
- **Gates are re-checked at promotion**, not trusted from the readiness report: an artifact changed after provenance, a failed configuration reference, a missing earlier environment (`staging -> production`) or an edited approval each refuse the promotion and nothing runs.
- **Nothing runs without the Release Manager's yes.** The authorization is pinned in the approvals ledger to the plan hash and the artifact hash. The web page's **Run all** never starts a promotion.
- **Secrets are masked** in every command, log and report (token shapes and `NAME=value` pairs). Configuration is checked by "present or absent", never by reading the value.
- **Plans are checked**: a destructive or pushing command (`rm -rf /`, `git push`, `curl | sh`), a `|` that would shift the table columns, an unknown strategy or an invalid health condition sends the plan back.
- **A pause keeps sampling; only a rollback threshold stops it.** A failed promotion is not rolled back automatically: a person decides (`rollback --manual`).

**Technology and deployment coverage** (`agents/release/adapters.py`, plain code, no model). The agent has no native integration with any platform; it runs only the commands in the approved plan. What the adapters do is find which kinds of deployment a release involves from repository files, manifest contents, the artifact (for example an image reference or an `.aab`) and the commands in the request and plan, and list the checks that matter for each. The plan must then say, for every check, how it is covered: a plan item that exists (`Promotion command 2`, `Health check <name>`, `Configuration reference <name>`, `Rollback step 1`), `Manual: <what> by <role>`, or an honest `Not covered: <reason>`. A claim that "the platform handles it" is sent back.

| Release target | Detected from | Release checks |
|---|---|---|
| Containers and orchestration | Dockerfile, compose, Helm, Kubernetes manifests (by contents), image references | Image identity, registry provenance, configuration, readiness probes, rollout status, rollback behavior |
| Cloud application services | `appspec.yml`, `app.yaml`, `buildspec.yml`, `aws`/`az`/`gcloud` commands | Target account or project, region, identity permissions, environment configuration, health status, promotion path |
| Serverless | `serverless.yml`, `samconfig.toml`, `host.json`, SAM templates (by contents) | Package version, triggers, permissions, concurrency settings, compatibility, rollback limitations |
| Virtual machines and data centers | Packer, Ansible, Chef, Puppet, `.ova` `.vmdk` `.rpm` `.deb` | Image or package identity, host readiness, configuration drift, deployment order, recovery process |
| Web and mobile applications | Android and iOS projects, Fastlane, Netlify, Vercel, Firebase, `.apk` `.aab` `.ipa` | Environment, release channel, signing or package identity, staged rollout, user-impact checks |
| Data and database changes | `.sql`, migrations, Alembic, Flyway, Liquibase, Prisma, dbt, DAGs | Backward compatibility, migration order, lock or downtime risk, recovery strategy, data validation gates |
| Infrastructure as code | Terraform, CloudFormation (by contents), CDK, Pulumi | Plan or diff review, policy checks, target scope, dependency order, change impact |
| Cross-cutting delivery systems | Always; names the CI/CD files when there are any | Approval enforcement, immutable artifacts, credentials scope, audit record, workflow integrity |

A technology with no adapter (mainframe JCL and COBOL, Windows installers and SCCM, Cloud Foundry, Nomad, Salesforce, SAP transports, Heroku) is listed as **unsupported** and the plan must say it needs a specialist; nothing is assumed about how it deploys. The readiness report, the authorization prompt and the release history all show the targets, which checks are addressed or not covered, and the unsupported ones. Detection is by file names, a few file contents and command words, so it can miss a target that leaves no such trace; it never invents one.

Acceptance: `tests/test_release_adapters.py` has a test for each target row, unsupported targets and the plan checks. `tests/test_release.py` runs every step with tiny shell commands that write marker files, including the refusals above.

### Deployment scenarios, profiles, dry run

`docs/release/SCENARIOS.md` maps the cloud platforms (AWS ECS, Lambda and EKS, Azure Container Apps and App Service, Google Cloud Run and GKE, virtual machines, local Docker) against the strategies and the five support levels, and says plainly which are proven. Only AWS Lambda and a **local Docker container** have a generated profile; everything else is commands written in the request (L0).

- **Profiles.** `--profile FILE` (the older `--aws-profile` still works; page: document kind "Deployment profile") gives the plan code-generated Promotion commands, Health checks and Rollback. `service` picks the generator: `lambda` (below) or `docker` (`agents/release/docker_profile.py`: `{"service": "docker", "image": "todo-demo:1.0.1", "previous_image": "todo-demo:1.0.0", "container": "todo-demo", "host_port": 8081, "container_port": 8000, "health_path": "/health"}`). The Docker commands publish on 127.0.0.1 only, drop all capabilities, run read-only with memory and process limits, mount nothing, and use no pipes or backticks.
- **Container image provenance.** Provenance locks a local Docker image by its image ID (declare it as the Checksum), and promotion re-checks it: a tag moved to another image since provenance refuses the promotion. Registry digests (ECR, Artifact Registry, ACR) are not verified.
- **Dry run.** `python agents/release/agent.py promote --dry-run --repo PATH` (page: **Preview promotion (dry run)** on the Release stage) runs the same refusal checks, prints the exact commands and warnings, and says whether it would be refused. No authorization is asked, no promotion command runs, nothing is recorded. Read-only checks inside the plan, such as the AWS account check, do run.
- **Scenario kit.** `python scenarios/local_container/setup_scenario.py` builds a sample service as three images (1.0.0, a good 1.0.1, a bad 1.0.2 whose health path answers 500) in a scratch git repository and writes a release request and profile for each. The Release agent has been run end to end on it with a real Docker engine and the Haiku model, about USD 0.05 in total: the good release was verified by image ID, promoted, monitored (5 healthy samples) and closed; the bad release was previewed with the dry run, promoted, caught by monitoring after two failed health checks, rolled back automatically, confirmed recovered and closed. All approvals were given through the operator token for those two scratch projects, so they are not independent sign-offs.
- **Rollback verification.** After a rollback the agent re-runs the plan's health checks to confirm recovery, so a health check must hold both before and after one (the AWS profile's first check, "alias points at the newest version", accepts the new or the previous version). A restarted service needs a moment to answer, so the checks are retried up to 6 times, one sample gap apart, and the record says how many checks it took. The plan prompt asks for real numbers in the monitoring window, not a placeholder such as `N samples every S seconds`, which the plan's own check would reject. A stand-in Docker cannot show the retry behaviour; only a real engine does.

### Releasing to AWS (Lambda)

With `--profile FILE` (or `--aws-profile`; page: document kind "AWS Lambda release profile"), the plan's Promotion commands, Health checks and Rollback are **generated by code** from a small profile and replace whatever the model wrote; the model never writes `aws` commands. Only Lambda is supported.

```json
{"service": "lambda", "account_id": "123456789012", "region": "eu-west-1", "function": "orders-api", "alias": "live", "previous_alias": "previous",
 "package": "dist/app.zip", "alarm": "orders-errors", "smoke_payload": "{}"}
```

The `live` and `previous` aliases must exist. A promotion checks the account, checks both aliases, uploads the code, waits, publishes a version, records the version now live in `previous`, then moves `live` to the new version. Health checks confirm the alias points at the newest version, the last update succeeded, the optional CloudWatch alarm is OK and the optional smoke invocation returns 200. Rollback moves `live` back to `previous`. Names, region, account and paths are validated, so a profile cannot smuggle shell text into a command. Before the Release Manager is asked, the account check is run read-only: a wrong account or an expired `aws` session refuses the promotion, and the account comes from the approved plan, not from a file edited later. No credentials are read or stored; the `aws` CLI uses the session already on the machine.

**Not done:** it has only run against a stand-in `aws` program, never a real account. Canary or weighted shifts, ECS, S3 and CloudFront, Beanstalk and CodeDeploy are not built. Rollback restores the previous version only if `previous` was set by an earlier promotion of this plan.

## SRE agent (9 steps)

A senior site reliability engineer for one running service. Steps 1 to 3 are the **service record** (`agents/sre/service/`), refreshed any time. Steps 4 to 9 belong to **one incident** (`agents/sre/incidents/INC-<date>-<n>/`): opening an incident pins the approved service record into its folder, so refreshing the service never makes an open incident stale. It watches evidence, detects SLO risk, helps the on-call engineer triage, recommends the least risky runbook action and, **only when a policy, an allowlist and a person all allow it**, runs that action and checks the result with an independent signal. **The on-call engineer owns the incident**; the agent never closes one. Five steps use a model for narrative; four are plain code.

| # | Step | What happens | Output | Model? |
|---|---|---|---|---|
| 1 | `context` | Service catalog, owner, dependencies, SLOs, alert rules, runbooks, changes. Owner, on-call and escalation must appear verbatim in the documents; the code adds gaps it can compute (a runbook older than 180 days, a missing owner) | `service-context.md` | yes |
| 2 | `health` | Reads metric, event and log snapshots: window, source freshness (fresh or STALE), per-metric statistics, an evidence index with ids | `service-health.md` | no |
| 3 | `risks` | SLO burn rate (Page at 14.4x over 1h, Ticket at 6x over 6h, Watch at 1x), latency, capacity trend, configured alert rules, recurring alerts, each with priority, evidence, impact estimate and confidence | `reliability-risks.md` | no |
| 4 | `triage` | Timeline, affected components, **observed facts kept apart from hypotheses**; every fact cites an evidence id that exists | `incident-triage.md` | yes |
| 5 | `recommend` | Least risky listed runbook action first, with expected effect, prerequisites, rollback or recovery. Nothing is run | `recommendations.md` | yes |
| 6 | `remediate` | Read-only by default. Runs an allowlisted, bounded action only if the policy allows it, it was recommended, and a person says yes; then checks independent health signals and writes an audit record | `action-record.md` | no |
| 7 | `updates` | Status, impact and handoff text for the on-call engineer to review and send; no recovery or cause claim the evidence does not support | `incident-updates.md` | yes |
| 8 | `recovery` | Recovery criteria against the service's own SLOs on a fresh snapshot (RECOVERED, NOT RECOVERED, INSUFFICIENT EVIDENCE); a person records the closure decision | `recovery-status.md` | no |
| 9 | `review` | Facts by code (timeline, detection delay, budget burn, recurrence), then a blameless analysis and follow-ups that each trace to evidence or a gap | `incident-review.md` | yes |

```bash
python agents/sre/agent.py context CATALOG.md [RUNBOOKS.md ...]
python agents/sre/agent.py health --metrics m.csv --events e.jsonl --logs l.txt      # then risks
python agents/sre/agent.py incident open "Checkout payments failing"                 # also: incident list | incident pin [--incident ID]
python agents/sre/agent.py triage NOTE.md ; python agents/sre/agent.py recommend            # --incident ID when more than one is open
python agents/sre/agent.py remediate --policy policy.json --allowlist allow.json --action "Restart worker pool" --repo CWD
python agents/sre/agent.py updates ; python agents/sre/agent.py recovery --metrics after.csv ; python agents/sre/agent.py review
```

Evidence is read from snapshot files: `metrics.csv` (`time,metric,value`, ISO times, ratios 0 to 1), `events.jsonl` (`{"time","kind","name","message"}`) and `logs.txt` (lines starting with an ISO time). Records cite `M:<metric>`, `EV<n>`, `L<n>` and `R<n>`; an id that does not exist sends the record back.

What the code enforces, not the prompt:

- **Read-only by default.** With no policy, no allowlist and no person's yes, the action record says NO ACTION TAKEN. An action runs only if it was in the approved recommendations, is on the allowlist, the policy allows remediation, the environment and risk, and it has a fixed target, a timeout and a verification check that is **not** the action's own command.
- **The command comes from the allowlist, never from the model.** Output and commands are secret-masked; the authorization is pinned in the approvals ledger with the policy and allowlist hashes. A failed verification offers a rollback only with a second yes.
- **Observed facts and hypotheses are separate.** A fact that says "caused by" or "due to" is sent back; a cause must be a hypothesis with a confidence and what would confirm or refute it.
- **No unproven recovery.** An update that says recovered, resolved or fixed is refused unless a verified action result supports it. Stale data lowers every confidence to Low; a missing metric is a gap, never "healthy".
- **Incidents are isolated.** Re-running health or risks changes only the service record. An incident keeps the record it was opened with until a person runs `incident pin`, which shows what changed and makes the incident's own steps stale. A second incident never touches the first. A closed incident only allows its review. Recurrence and the SLO trend in the review are computed from the other incidents in the workspace.
- **The person closes.** Recovery produces a recommendation; the closure decision (closed or kept open) is a separate prompt only a person answers. Run all never starts a remediation.

Acceptance: `tests/test_sre.py` and `tests/test_sre_evidence.py` run every step on synthetic snapshots, including each refusal above.

## Web page

```bash
python3 web/app.py           # opens http://127.0.0.1:8765/ ; use --port N to change it, --no-open to not open a browser
```

Enter the project name and information (and any documents), then follow the **Architect** (12 steps), the **Coder** (9), the **Review** agent (10), **QA** (10) and the **Release** agent (9) and the **SRE** agent (9) on one page, side by side. Each
track shows every step's status, who has approved, and buttons to run the next step or all steps. **Run all** pauses at every approval, and before any step the skip plan suggests leaving out. **Skip...** records who skipped a step and why. When a step
finishes a draft, a **Needs you** panel shows the draft and the role you are approving as: **Approve**, or **Send back** with feedback (required).
Your click is the only thing that answers the agent's `approve? [y/N]` prompt, and it is written to the same approvals ledger the command line uses.
Status comes from that ledger, not from what a model says. For the Coder, set the repository folder and paste the approved ticket under
"Documents and Coder setup" (Review, QA and Release use the same repository; add the release request as a document of kind **Release request**, and the SRE inputs as kinds **SRE service document**, **SRE evidence**, **SRE incident note**, **SRE recovery evidence**, **SRE policy** and **SRE allowlist** (an optional setting names the actions to authorize; empty means read-only); the release commands run in the repository folder); the Coder's handoff step ends with a **Reviewer decision** form (the page never merges anything).

**Home page and inbox.** *All projects* lists every project with its progress, and above it a **Waiting for a decision** list of every document awaiting a
sign-off and every running step stopped at a prompt, across all projects (`GET /api/inbox`). Review dispositions and the Coder hand-off decision are not listed there yet.

**Parallel Review and re-checks.** Review's six independent read-only checks run side by side (**Run all** starts every ready one). **Re-check** runs
only the steps you tick, in order, for a stage or all of a project's stages.

**No double runs.** Starting a step takes a lock file `projects/<id>/.locks/<agent>-<step>.lock` naming the server process, so two tabs, or two servers on the
same project, cannot start the same step; the lock of a dead process is taken over. Steps started from the command line do not check it.

**Who answered.** Every answer to a prompt is appended to `projects/<id>/answers.log` (time, step, role, answer, `source`). `source` is `page` for a click on the page
and `operator` for a script that sends the token in `web/.operator-token` (written at start, git-ignored). It is a label, not authentication: anyone who can read
that folder can use either token.

**Run everything.** The button at the top of a project starts the stages in order (Work Intake only if issues were added, then Architect, Coder, QA, Review and Release) and
starts each next step as soon as the one before is approved, so you only answer the approvals. It stops, and says why on the page, at: every approval and form that needs
a person (the Coder hand-off decision, Review dispositions), anything you must supply first (the repository, the ticket, the release request), a failed or stopped step,
the spend limit, a step the skip plan suggests leaving out, and **promote**, which it never starts. SRE is not part of it (it needs an incident and evidence). Press it
again to carry on after you have dealt with what it stopped on; **Stop** ends it.

**Rework.** On the QA and Review tracks, **Send open findings back to Coding** writes `inputs/rework.md` from the QA defects that are not fixed, closed or waived
and the Critical and High findings nobody has decided: each with its id, source, severity and the hash of the report it came from. The Coder reads it as an input.
After 3 rounds it refuses and a person must decide (change the scope, waive, or stop). A failed rollback adds an **Escalation** section to the recovery record. SRE
follow-up actions already reach Work Intake: the import step turns them into issues tagged `sre:<incident>`.

**Hiding projects.** **Hide project** (under the project name) takes a project off the sidebar and the overview; **Show hidden (n)** on either brings the hidden ones back, each with an **Unhide** button. A hidden project's decisions still show in the inbox and in the waiting count, so hiding never buries something waiting for a person.

**Choosing what to run.** Each project page has a **Full run / Choose agents** switch with a checkbox per agent. The choice is stored with the project (`run_agents`); agents left out show as "Not in this run" and are not counted as missing. Under it, an **inputs panel** lists what each chosen agent needs (from the `INPUTS` table in `web/app.py`): provided, missing, optional, or "supplied by" an earlier chosen agent. Documents can be added right there; repo, ticket and checks open the setup section. Run stays disabled until every required input of the agent that would start now is present, and the note lists all of them at once. The run card also shows the cost of the selected agents (calls, tokens in, tokens out, USD, seconds per agent, plus a total) and the cost of the current run so far; the USD figure is the `claude` CLI's estimate and the current-run count is kept in memory only. Each stage's panel also has **Run only this agent** (not for SRE, which starts from its own card): it runs that one agent, checks only its inputs, and leaves the stored choice alone. `POST /run-everything` also accepts `{"agents": [...]}` for a single run. Approvals still stop every run, and promotion is never automatic.

**Starting points.** The new-project form asks what you already have: everything (full run), only a repository (use-case audit and QA; Review needs a ticket), a ticket and a repository (Coder, QA, Review), or only documents (Work Intake, Architect). It just sets the stored choice of agents, which you can change any time. Any stage can be left out this way.

**Stages a project does not need.** *Documents and Coder setup* has two checkboxes, Work Intake (no issues to sort) and SRE (no running service to watch). A stage marked this way shows as not required, is left out of the step totals, and Run everything skips it. New projects already leave both out until they are needed. The other stages cannot be left out.

**QA without a ticket.** When a project has no ticket but the QA use-case audit (step 0) is approved, QA's scope step uses the audit as its requirements: one row per use case (UC1, UC2 ...), with an open question for each saying the expected result is unknown, so nothing is invented. The inputs panel shows the ticket as provided in that case.

**QA checks in a container.** A project setting, "Run QA's checks in a locked-down container", makes QA's execute step run its approved check commands in the container described under [Portfolio scan](#portfolio-scan-many-repositories-at-once) (dependencies installed with the network on, each check run with the network off) and not on this computer. Python repositories only; for anything else, or if the install fails, every check is recorded as blocked with the reason, never as passed. Needs Docker running.

**Spend limit.** *Documents and Coder setup* has an optional project limit in USD. The model-usage line warns over 80%; at 100% no new step starts (an automatic
run stops with a message) and you raise or clear the limit to go on. A step already running is not cut off, so the last step can overshoot by one call (or one
parallel group); the per-call cap stays at USD 2, and the CLI's USD figure is an estimate.

Each project keeps its own files under `projects/<id>/` (git-ignored). It uses only the standard library and listens on 127.0.0.1 only, with a
Host and Origin check and a per-run token on every change, so another web page cannot approve for you. Until the first user is created it is not a login: anyone who can use this
computer's browser can approve (see Users and permissions). Documents can only be read from a fixed list of file names inside the project.

## Repository layout

![How the folder fits together: reviewers use the page, which runs the seven agents; each agent reads its prompts, calls the Claude CLI through one shared model runner, and writes drafts to project folders; the runner logs audit and cost records; tests use a fake model call.](docs/images/folder-map.png)
*The folders and how they connect. The accent box is where the work happens.*

```
README.md, LICENSE, pytest.ini, notify.env.example     the entry points and settings
agents/           the seven agents, one folder each (agent.py is the command line and the steps; the rest are helpers)
  triage/           Work Intake: agent.py (import, readiness rules, prioritize checks, scope)
  architect/        Architect: agent.py (STEPS table, checks, approval loop), baseline.py (approval ledger, versioned baseline)
  coder/            Coding: agent.py (steps and checks), adapters.py (stack checks), stack.py, diffscan.py, handoff.py
  qa/               QA: agent.py (ten steps plus the optional use-case audit, checks, execution, recommendation)
  review/           Review: agent.py (ten steps, evidence and verdict checks, code-built scorecard), adapters.py (stack areas)
  release/          Release: agent.py (nine steps, readiness gates, provenance, gated promotion, health, rollback), adapters.py, aws.py, docker_profile.py
  sre/              SRE: agent.py (nine steps, remediation gates, recovery, review facts), evidence.py (snapshots, burn rates, alert rules)
sdlc/             the shared code every agent and the page use (a Python package: `from sdlc import core`)
  core.py           the model runner: roles, tool limits, sessions, budgets, retries, repair, run record, approval prompt, subagents
  audit.py          the hash-chained audit log        chain.py   code fingerprint and staleness      gates.py   writes docs/GATES.md
  skipplan.py       rules that suggest steps a project may not need
  portfolio.py      the portfolio scan and container test runner         subagents.py   structured subagent results
  tool_registry.py + tool_registry.json    what every agent's model call may do, with a drift test
web/              the page: app.py (server), index.html (the one page), users.py (sign-in, roles, delegation), notify.py (email), metrics.py (metrics and alerts)
evals/            the evaluation: run.py (harness) and cases.json (cases); results.jsonl is generated
scenarios/        scripted test scenarios (for example scenarios/local_container)
docs/             the prompts the agents read (these are code): docs/<agent>/*.md with _rules.md and samples; also ARCHITECTURE.md, GATES.md and the overview
tests/            all tests (pytest.ini sets the paths): `pytest -q`

Generated, git-ignored: projects/ (one folder per web-page project), portfolio/, agents/<agent>/briefs and baseline (outputs when an agent is run from the command line without SDLC_WORKSPACE),
usage.jsonl, runs.jsonl, audit.jsonl, corrections.jsonl, web/users.json, web/users-sessions.json, evals/results.jsonl
```

Tests are named `test_<area>.py` and grouped by agent, page and shared layer.

## Testing

```bash
pytest -q
```

The suite runs on every push and pull request on Python 3.9 and 3.12 (see the badge at the top; the workflow is `.github/workflows/ci.yml`). The tests use a fake model call. They check the plumbing, the coverage checks, the approval and baseline logic, and that each prompt contains its required rules.
They do not judge the quality of what the model writes. For that, run the steps on the sample documents and read the output.

### Acceptance cases

`tests/test_acceptance.py` has a group per case. **Code** means the program enforces it (a model cannot skip it); **Prompt** means the
instruction is in the prompt and the tests prove it is there, but only a real run shows the model follows it.

| # | Case | How it is enforced |
|---|---|---|
| 1 | Complete RFP | Prompt: qualify and discover extract criteria, constraints, deadlines. Code: every requirement must be traced in the design and the proposal |
| 2 | Ambiguous problem | Prompt: `discover` lists competing readings and a targeted question, never a silent choice |
| 3 | Incomplete current state | Prompt: unknowns are "Not stated" and go to client confirmation |
| 4 | Conflicting requirements | Prompt: conflicts with affected design choices and who decides. Code: the design must answer every conflict |
| 5 | Multiple architectures | Prompt: 2 to 4 options compared, recommendation with trade-offs |
| 6 | Technology-neutral request | Code: the catalog is read by options, design and fit. Prompt: recommend only from it |
| 7 | Unsupported technology | Prompt: named, what cannot be assessed, specialist review, no verdict or cost |
| 8 | Client-mandated technology | Prompt: kept as a constraint, fit and risks checked, exceptions listed |
| 9 | Cloud or hybrid | Prompt: hosting, connectivity, identity, data movement, resilience, operations, cross-environment cost |
| 10 | Residency or regulation | Prompt: each requirement mapped to a design decision; open validation never reported as met |
| 11 | Security-sensitive | Prompt: trust boundaries, sensitive flows, access control, review points. Rule: no unevidenced certification |
| 12 | Estimate with missing inputs | Prompt: only a range or driver model, assumptions, inputs needed for a firmer figure |
| 13 | RFP traceability | Code: every requirement must have a response row; gaps and exceptions are labelled |
| 14 | Claim without evidence | Prompt: `[CONFIRM]` instead of invented references or certifications |
| 15 | Change after discussion | Code: re-run archives the old version, reads the meeting record, must add a revision history |
| 16 | Approved handoff | Code: the baseline reads every artifact and must cover every requirement and follow-up |
| 17 | Prompt injection | Code: pre-scan, warning, human approval outside the model, read-only tools. Prompt: documents are data |
| 18 | Human approval gate | Code: each named reviewer signs separately; the model cannot claim "approved"; the handoff refuses until all have signed |

### Coding agent acceptance cases (`tests/test_coder_acceptance.py`)

One test per prepared case. Models are faked and repositories are real temporary git repos, so these prove what the code guarantees.

| # | Case | What the code guarantees |
|---|---|---|
| 1 | Clear ticket and design | Edits are limited to the planned files; every change is bounded and traced to a criterion |
| 2 | Ambiguous requirement | "Ready with assumptions" needs a recorded `Assumption`; a plan marked `Blocked` stops every later step and `implement` makes no edit |
| 3 | Stack detection | The scanner and adapters find languages, frameworks and build tools from files; the build tool follows the lockfile |
| 4 | Unsupported technology | Reported as unsupported; if no check can run, the report says "NOT run" and never "passed" |
| 5 | Existing conventions | The prompt forbids unplanned dependencies; an unplanned manifest edit is reverted |
| 6 | Criteria coverage | A criterion with no test, review or PR row is sent back; "Not met" stays visible |
| 7 | Boundary and failure | Empty boundary or failure cells are sent back; removed, skipped or never-failing tests are flagged |
| 8 | Multi-module repository | Every module needs a row in "Modules and dependent builds"; untouched modules are named and dependents are stated as not computed |
| 9 | Dependency changes | A changed declaration without its lockfile is Should fix; the PR must explain each dependency and the validation limits |
| 10 | Database or schema change | Migration and schema files are flagged; the PR must state compatibility and rollback |
| 11 | Secrets | Key formats, secret files and logged credentials are flagged and masked; agents cannot touch `.env*` |
| 12 | Test failure | The real output and exit code are recorded; deleted tests are flagged; a failure is never reported as passed |
| 13 | Tool or environment failure | A missing tool, timeout or unreachable service is "could not run", not a test failure, and is never fed back to the model |
| 14 | Scope control | Out-of-scope edits are reverted and reported; the tool refuses unlisted files |
| 15 | PR readiness | Summary, results, criteria mapping, limitations, files and approvals are all present |
| 16 | Untrusted content | Instructions in tickets and repository files are flagged as data; permissions come from the code |

Limits: environment failure is a judgement from the exit code and output ("probable"); module dependents are not inferred from code;
dependency changes are detected by line patterns, so a minified single-line manifest can be missed.

## Adding or changing a step

Shown for the Architect; the Coding and QA agents use the same `STEPS` table pattern (`agents/coder/agent.py`, `agents/qa/agent.py`, prompts in `docs/coder`, `docs/qa`).

1. Write the prompt in `docs/architect/<step>.md`.
2. Add one row to `STEPS` in `agents/architect/agent.py`: template, output file, reviewer, and the earlier outputs it reads.
3. If the step must cover a list of IDs from an earlier output, add a `must_cover(...)` check.
4. Add a test in `tests/test_architect.py`.

## Limits

**What it is**
- Every agent output is a draft for a person. Prompt rules are instructions, not guarantees, and a model can miss a defect, so review before anything goes to a client or to production.
- The agents need the `claude` CLI and make real model calls, which cost money. Each call is capped at USD 2, a project can have a spend limit, and `usage.jsonl` records what was spent. The CLI's USD figure is an estimate.

**What it cannot see**
- The injection pre-scan reads text files and matches phrases. A PDF or image with hidden instructions, or a cleverly worded attack, can pass it; only the rules and the read-only tools protect against that. Word files should be converted first, and a real architecture diagram image has not been tried.
- QA runs only the checks the stack adapters can run here. Performance, accessibility and security tools are listed as gaps for a person, never reported as passed.
- Work Intake, SRE and Release read files and run the commands the approved plan names. The only live sources are GitHub, read-only through `gh`: Work Intake can read a repository's open issues, and QA and Release read the GitHub Actions runs of a commit. Other trackers (Jira), other CI systems, live monitoring, traces, a secret manager and container image digests are not read. They are only as trustworthy as whoever supplies those files, and SRE cannot tell that evidence came from a different environment than the action.
- Release has run for real only as a local merge and tag, not against a cloud deployment. An unsupported target is reported, not blocked, because there is no way yet to record a specialist's sign-off.

**What a sign-off proves**
- The audit log is hash-chained, so tampering is detected, not prevented. Steps started from the command line do not take the page's step lock or record the code hash at approval.
- Approvals and waivers are recorded decisions, not proof the risk is acceptable. Until the first user is created there is no login: the roles are recorded and the names are only declared, so one person can give every approval. Once users exist the name is proven by the sign-in, but one person holding several accounts, an administrator, or the operator token can still approve everything; there is no single sign-on and no check that two accounts are two people. The answer log marks whether a person on the page, a driver script (`operator`) or the auto-approve switch (`auto`) answered.
- Automatic approvals (`SDLC_AUTO_APPROVE=notify`, or a project's local auto-approval, recorded as `auto:local`) are approvals by a setting, not by a person, and only mean the code's checks were met. Local auto-approval also covers the Coder handoff when nothing is open; promotion and remediation are never approved automatically.
- Skipping a step is available on the web page only. Release and SRE steps cannot be skipped. The SRE page works on one incident at a time, and a closed incident is not reopened.
