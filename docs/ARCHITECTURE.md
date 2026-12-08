# Architecture views

One overview and three detail views. Every arrow is a handoff of a named artifact, and every box on the left of a gate waits for a person. The full list of who approves what is in [GATES.md](GATES.md) (generated from the code).

## Shared services (in every view)

| Service | What it does | Where |
|---|---|---|
| Approvals ledger | One JSON line per approval: step, file, sha256, reviewer role. Status is read from here, never from what a model says. | `<stage>/briefs/approvals.log` |
| Baseline | An immutable `baseline/vN` copy of the approved Architect artifacts with a manifest of hashes and approvers. | `architect/baseline/` |
| Staleness | A step goes stale when an earlier step is re-approved, its file is edited after approval, or the scope, design or code it was approved against changes (hash recorded at the click). | `baseline.problems`, `sdlc/chain.py`, `web/app.py` |
| Evidence manifest | What the approvals cover: each stage's closing document, hash and approvers, the code fingerprint, waivers, stale steps. | `GET /api/projects/<id>/evidence` |
| Audit log | One append-only, hash-chained log: who, what, on what, result, when. Release and SRE commands are not run if they cannot be recorded. | `projects/<id>/audit.jsonl`, `python3 -m sdlc.audit verify` |
| Artifact records | The documents themselves, each a draft until a person approves it. | `<stage>/briefs/` |

## Overview

```mermaid
flowchart LR
    T["Work Intake<br/>Product owner approves scope"] -->|"approved-scope.md"| A["Architect<br/>Solution architect approves design"]
    A -->|"solution-baseline.md (immutable vN)"| C["Coder<br/>Reviewer decides the hand-off"]
    C -->|"change + hand-off package"| Q["QA<br/>QA lead and developer approve"]
    C -->|"change + hand-off package"| R["Review<br/>Tech lead decides findings"]
    Q -->|"qa-recommendation.md"| M["Release<br/>Release manager approves production"]
    R -->|"disposition-record.md"| M
    M -->|"deployment-log.md, rollout health"| S["SRE<br/>On-call engineer owns incidents"]
    S -->|"follow-up actions, tagged sre:incident"| T
    Q -.->|"open defects (send back)"| C
    R -.->|"undecided Critical and High findings (send back)"| C
```

QA and Review do not read each other's output. Review looks at the change against the design and code-level risk; QA runs and judges behaviour against the acceptance criteria. Release needs both.

## Engineering view: Work Intake, Architect, Coder

```mermaid
flowchart TB
    I["Issues, README, SRE follow-ups"] --> T1["Work Intake: import, readiness, prioritize"]
    T1 -->|"triage-plan.md"| T2{{"Product owner approves scope"}}
    T2 -->|"approved-scope.md"| A1["Architect: 12 steps"]
    A1 -->|"design, fit, delivery, proposal"| A2{{"Named reviewers sign each step"}}
    A2 -->|"handoff, baseline vN"| C1["Coder: detect, plan, implement, tests, handoff"]
    C1 -->|"bounded fix loop, then a person decides"| C1
    C1 --> C2{{"Reviewer decision: approve, changes, reject"}}
    C2 -->|"never merged by the agent"| OUT["change on its own branch"]
    X["QA defects / Review findings"] -.->|"inputs/rework.md, at most 3 rounds"| C1
    GATE(["Shared: ledger, staleness, audit"]) -.- T2
    GATE -.- A2
    GATE -.- C2
```

If the approved scope or design changes after the Coder started, the Coder's approvals go stale and are repeated.

## Assurance view: QA and Review

```mermaid
flowchart TB
    CH["Change and hand-off package"] --> Q1["QA: scope, risk, coverage, design, automate, execute, explore, non-functional, defects, recommend"]
    CH --> R1["Review: context, six independent checks in parallel, verify, report, disposition"]
    Q1 -->|"checks the stack can run"| QR["PASS / FAIL / FLAKY / BLOCKED / NOT RUN"]
    QR -->|"anything not run is a gap, never a pass"| Q2{{"QA lead and developer approve"}}
    R1 --> R2{{"Tech lead decides every Critical and High: fix or waive (30 / 14 days max)"}}
    Q2 -->|"open defects"| RW["Send back to Coding"]
    R2 -->|"undecided findings"| RW
    RW -->|"inputs/rework.md with ID, source, evidence hash"| CODER["Coder"]
    CODE["Code changes after approval"] -.->|"QA and Review approvals go stale"| Q2
    CODE -.-> R2
```

Retries are bounded: QA re-runs a failing check a fixed number of times to expose a flaky one, the Coder's fix loop is bounded, and rework is limited to 3 rounds. After that a person decides (change the scope, waive, or stop). An inconclusive result is reported as such, not as a pass.

## Operations view: Release and SRE

```mermaid
flowchart TB
    RQ["Release request, plan, readiness, provenance, config"] --> P{{"Release manager says yes to the exact commands"}}
    P -->|"audited, masked, never automatic"| PR["Promote"]
    PR --> MO["Monitor: sample health checks"]
    MO -->|"rollback threshold reached"| RB["Rollback (pre-approved)"]
    MO -->|"pause threshold / not monitored"| PA["Pause: a person decides"]
    RB -->|"health not confirmed"| ESC["Escalation: tell on-call, open an SRE incident"]
    MO --> S1["SRE: health, risks, incident triage, recommend"]
    ESC --> S1
    S1 --> S2{{"On-call approves"}}
    S2 -->|"policy + allowlist + person's yes"| RM["Remediate (allowlisted action)"]
    S1 --> RV["Incident review: follow-up actions"]
    RV -->|"sre:incident"| TR["Work Intake register"]
```

Provenance locks the artifact hash and promotion re-checks it, so Release deploys the artifact that was verified. A Critical or High review finding blocks production unless a waiver is on record.

## Supported technology scope

| Area | Supported now | Everything else |
|---|---|---|
| Stacks (Coder, QA, Review) | Detected by adapters from repository evidence; the adapters decide which checks can run | Reported as unsupported or a gap for a specialist |
| Release target | Local commands from the approved plan; AWS Lambda has code-generated commands (`--aws-profile`) | Reported as unsupported, not blocked: the Release manager reads the warning and decides. There is no specialist sign-off record yet. |
| Evidence | Files given to the agents | Not read: issue tracker, live monitoring, traces, build system, secret manager, container image digest |

An unsupported adapter, an unrunnable check, or missing evidence is reported as **not run, blocked, a gap or not verified**. It is never shown as passed.

To add a stack, add an adapter in `agents/coder/adapters.py` (and `agents/review/adapters.py`, `release` adapters for a deployment target); the plan then lists it instead of the gap.

## Acceptance checks and where they are tested

| Check | Test |
|---|---|
| Missing or invalid human approval blocks the gate | `test_problem_not_approved`, `test_later_steps_refuse_to_run_before_the_earlier_ones_are_approved` |
| Changes to approved scope, design or code invalidate approvals | `test_a_qa_approval_goes_stale_when_the_code_it_was_given_changes`, `test_the_fingerprint_changes_with_production_code_but_not_with_tests` |
| QA failures and Review findings route back to Coding with evidence | `test_open_defects_and_undecided_findings_go_back_to_the_coder_with_their_evidence`, `test_rework_is_bounded_and_then_a_person_must_decide` |
| Release uses the artifact that passed the gates | `test_promotion_is_refused_when_the_artifact_changed_after_provenance` |
| Failed deployment checks pause or roll back; a failed rollback escalates | `test_a_rollback_that_leaves_the_service_unhealthy_is_reported_unsafe`, `test_a_failed_rollback_names_who_to_tell_and_a_good_one_does_not` |
| SRE cannot change production without policy, allowlist and approval | `test_remediation_is_refused_and_nothing_runs_unless_every_condition_holds`, `test_an_action_not_on_the_allowlist_never_runs_even_if_it_was_recommended` |
| Unsupported adapters and missing evidence are unverified | `test_targets_with_no_adapter_are_disclosed_as_unsupported_and_never_assumed`, `test_missing_evidence_is_told_apart_from_failed_evidence_and_blocks_production` |
| Approvals, answers, runs, commands and decisions are auditable | `test_rows_are_chained_and_tampering_is_detected`, `test_a_release_command_is_recorded_and_is_not_run_when_it_cannot_be_recorded`, `test_the_audit_log_records_runs_and_answers_with_who_and_stays_verifiable` |
| SRE follow-ups trace back to Work Intake | `test_sre_follow_ups_become_issues_that_say_they_need_detail` (issues tagged `sre:<incident>`, made by `sre_followups` in `agents/triage/agent.py`) |

## What this does not do

- The audit log shows tampering, it cannot prevent it: anyone who can write the folder can rewrite the whole file. Real enforcement needs a server that owns the actions.
- Approvals record a role and a source (page or driver), not a verified person.
- The model's own tool use inside a `claude` call (reading files) is limited by its tool list and deny rules, and is not logged call by call; the call itself, its model, cost and result are.
- Steps started from the command line do not take the web page's step lock and do not record the code hash at approval, so those approvals are not made stale by a later code change.
