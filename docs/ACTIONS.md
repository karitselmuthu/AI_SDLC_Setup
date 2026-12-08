# Action lists: Work Intake to Release

What happens at each stage, who does it, who approves it, what is handed on, and what is still open. It follows the order of the pipeline. Every step name below exists in the agent's `STEPS` table; a test fails if a step is missing from this page.

**Who does it:** *Model* (the agent drafts with a model call, then plain code checks the draft), *Code* (plain code, no model call), *Person* (a named human decides). Every draft needs a person's approval for each listed role; nothing an agent writes is final.

```
Work Intake -> Architect -> Coder -> QA and Review -> Release -> (running service: SRE) -> back to Work Intake
```

---

## 1. Work Intake (`agents/triage`): from raw issues to an approved scope

**Receives:** issue files (csv, json, markdown) and, from the SRE agent, the follow-up actions of an incident review. **Hands on:** `approved-scope.md` (only Ready issues decided Start now) to the Architect. **Approver:** Product owner, at every step.

| # | Step | Action | Who does it | Output |
|---|---|---|---|---|
| 1 | `import` | Read the issues and SRE follow-ups into a register without changing them; list duplicates, untitled rows, unreadable files | Code | `issue-register.md` |
| 2 | `readiness` | Score each issue out of 100 by fixed rules; list what is missing | Code | `issue-readiness.md` |
| 3 | `prioritize` | Propose an order and a decision per issue (Start now, Next, Defer, Needs detail first); checked so a not-Ready issue is never Start now | Model + code checks | `triage-plan.md` |
| 4 | `scope` | Write the approved scope from the Ready issues decided Start now | Code | `approved-scope.md` |

**Open actions**
- Reads files only: no issue tracker connection.
- Nothing forces the Architect to start from the approved scope.
- Readiness is a checklist, not a judgement of value.
- Evaluation baseline: first draft and checks-met both 50% (6 runs); the vague-issues case is the weak one.

---

## 2. Architect (`agents/architect`): from a request to a signed, versioned solution baseline

**Receives:** project description, RFP, notes, diagrams, inventories, standards (and the approved scope). **Hands on:** `solution-baseline.md` and a read-only `baseline/vN/` to the Coder (a person writes or approves the ticket). **Approvers:** Account lead, Lead solution architect, Delivery lead, Security, Compliance, Legal and Finance reviewers, depending on the step.

| # | Step | Action | Who does it | Output | Approved by |
|---|---|---|---|---|---|
| 1 | `qualify` | Decide whether and how to pursue; list what is known and missing | Model | `opportunity-brief.md` | Account lead |
| 2 | `discover` | Requirements register with ids (R-001...), conflicts and questions | Model | `requirements.md` | Account lead; Lead solution architect |
| 3 | `assess` | Current state from the documents; unknowns marked "Not stated" | Model | `current-state.md` | Lead solution architect |
| 4 | `options` | Two to four options compared, with a recommendation | Model | `solution-options.md` | Lead solution architect; Account lead |
| 5 | `design` | Target architecture: components, interfaces, boundaries, data flows, hosting, an infrastructure view (resource diagram and table) and a monthly cost estimate per resource, security, resilience, traceability of every requirement; Mermaid diagrams | Model + code checks | `target-architecture.md` | Lead solution architect |
| 6 | `fit` | Enterprise fit: each component and interface against standards, security and compliance | Model + code checks | `enterprise-fit.md` | Lead solution architect; Security; Compliance |
| 7 | `delivery` | Phases, roadmap, dependencies, handling of every exception | Model + code checks | `delivery-approach.md` | Delivery lead; Account lead |
| 8 | `economics` | Rough-order-of-magnitude estimate | Model | `rom-estimate.md` | Delivery lead; Finance; Account lead |
| 9 | `proposal` | Client-facing proposal package (no rate card, cost or margin) | Model | `proposal-package.md` | Account lead; Lead solution architect; Delivery lead; Security; Legal; Finance |
| 10 | `discuss` | Discussion pack for the client meeting | Model | `discussion-pack.md` | Account lead; Lead solution architect |
| 11 | `record` | Opportunity record and change history from meeting notes | Model | `opportunity-record.md` | Account lead |
| 12 | `handoff` | Refuses unless every artifact is approved, unedited and not stale; then publishes the baseline | Code | `solution-baseline.md`, `baseline/vN/` | Account lead; Lead solution architect; Delivery lead |

**Open actions**
- `design` now includes an Infrastructure view (resource diagram and table, checked by code against the components). The page shows the diagram as a code block, not a picture: a rendered picture needs a diagram library saved with the page.
- The cost estimate's prices come from the model's general knowledge and are not verified; code checks only that every resource has a row, not the arithmetic.
- Nothing yet compares the designed infrastructure with what the Release plan later targets.
- Quality of cheaper models on the design step is not measured beyond the two evaluation cases (baseline: checks met 100%, first draft 83%).

---

## 3. Coder (`agents/coder`): from an approved ticket to a reviewed change

**Receives:** the approved ticket, the Architect's baseline and a repository. **Hands on:** a change on a new git branch, tests, pull-request text and `handoff-package.md` for the human reviewer, who makes the merge decision (the agent never merges or pushes). **Approvers:** Tech lead and Ticket owner; the human code reviewer at the end.

| # | Step | Action | Who does it | Output | Approved by |
|---|---|---|---|---|---|
| 1 | `understand` | Turn the ticket into an implementation plan; ask questions where the ticket is unclear | Model | `implementation-plan.md` | Tech lead; Ticket owner |
| 2 | `inspect` | Read the repository: structure, conventions, where the change goes | Model + code checks | `repository-inspection.md` | Tech lead |
| 3 | `detect` | Detect the stacks and the checks that apply | Code | `stack-profile.md` | Tech lead |
| 4 | `plan` | The bounded change plan (at most 12 changes, each tied to a criterion) | Model + code checks | `change-plan.md` | Tech lead; Ticket owner |
| 5 | `implement` | Make the edits on a new branch, fenced to the planned files; the report is built from git | Model edits + code | `implementation-report.md` | Tech lead |
| 6 | `tests` | Add developer-level tests (test files only); code runs the repository's checks | Model + code | `test-report.md` | Tech lead |
| 7 | `review` | Read the whole change before handoff | Model + code scans | `review-report.md` | Tech lead |
| 8 | `pr` | Write the pull-request text | Model + code checks | `pull-request.md` | Tech lead; Ticket owner |
| 9 | `handoff` | Package everything for the human reviewer; no model call | Code | `handoff-package.md` | Reviewer (merge decision) |

**Open actions**
- Evaluation baseline is the weakest after SRE: checks met and first draft both 50% (6 runs).
- The `inspect` check can wrongly flag a bare document name such as `implementation-plan.md` as a missing file, and the model often forgets the `new:` marker for planned files in an empty repository.
- `implement` is the costliest step (about $28 over a whole project on a default model); its budget cap is $15 per run, other agents $6.
- A retried editing call may repeat edits the stopped call had already made; the diff scan covers it but does not prevent it.

---

## 4. QA (`agents/qa`) and Review (`agents/review`): independent assessment of the change

Both read the same ticket and repository and run independently of the Coder.

### QA

**Hands on:** `qa-recommendation.md` to the Release Manager; a person makes the release decision. **Approvers:** QA lead; a Developer (QA cannot approve its own findings); a Release owner reads the recommendation.

| # | Step | Action | Who does it | Output | Approved by |
|---|---|---|---|---|---|
| 0 | `usecases` | Optional audit of the use cases found in the repository; stands in for a ticket when none exists | Model | `use-case-audit.md` | QA lead; Developer |
| 1 | `scope` | Test scope from the ticket and change | Model | `test-scope.md` | QA lead; Developer |
| 2 | `risk` | Risk-based plan | Model | `risk-plan.md` | QA lead |
| 3 | `coverage` | Test approach and coverage | Model | `test-approach.md` | QA lead |
| 4 | `design` | Test cases traced to criteria | Model | `test-cases.md` | QA lead; Developer |
| 5 | `automate` | Write automated tests | Model edits + code | `automation-report.md` | QA lead |
| 6 | `execute` | Run the approved checks (optionally in a locked-down container); results by code | Code | `execution-report.md` | QA lead |
| 7 | `explore` | Exploratory testing notes | Model | `exploration-report.md` | QA lead |
| 8 | `nonfunctional` | Performance, accessibility, security, reliability, compatibility | Model | `nonfunctional-report.md` | QA lead |
| 9 | `defects` | Defect report | Model | `defect-report.md` | QA lead; Developer |
| 10 | `recommend` | Quality recommendation, built from the records | Code | `qa-recommendation.md` | Release owner |

**Open actions**
- Runs only the checks the stack adapters can run here; performance, accessibility and security tools are listed as gaps for a person, never as passed.
- Evaluation baseline: checks met 100%, first draft 83%.

### Review

**Hands on:** `review-report.md` (scorecard) and `disposition-record.md`; unresolved Critical and High findings go to a person. **Approvers:** Senior reviewer at every step; the Tech lead signs the report and takes the disposition.

| # | Step | Action | Who does it | Output | Approved by |
|---|---|---|---|---|---|
| 1 | `context` | Record the change under review (the diff) | Code + model | `review-context.md` | Senior reviewer |
| 2 to 7 | `correctness`, `interfaces`, `security`, `reliability`, `accessibility`, `cost` | Six read-only checks that can run side by side; each finding cites a real file and line | Model + code checks | `*-findings.md` | Senior reviewer |
| 8 | `verify` | Verify the findings | Model | `verification.md` | Senior reviewer |
| 9 | `report` | Scorecard and routing of unresolved High findings | Code | `review-report.md` | Senior reviewer; Tech lead |
| 10 | `disposition` | Decide each unresolved Critical or High finding: fix, defer or waive (a waiver expires and needs a second approver) | Person + code | `disposition-record.md` | Tech lead |

**Open actions**
- Evaluation baseline: checks met 67%, first draft 47% (15 runs); the planted-problems-found rate is 89%.
- A waiver reason is checked for length and overlap with the finding, not for truth; no waiver for Medium and below; no waiver register across projects.
- Subagents were tried for `security` and `interfaces` and gave no benefit; they stay off.

---

## 5. Release (`agents/release`): from an approved artifact to a recorded production release

**Receives:** the release request, the QA and Review records, the repository. **Hands on:** a recorded release, rollout health, `release-history.md`, and a running service for the SRE agent. **Approvers:** the Release Manager signs every record and authorizes the promotion; a Deployment operator also signs the plan. The agent never approves production.

| # | Step | Action | Who does it | Output | Approved by |
|---|---|---|---|---|---|
| 1 | `request` | Release record: artifact, version, commit, checksum, target, window, rollback criteria; copied facts, never invented | Model | `release-record.md` | Release Manager |
| 2 | `readiness` | Readiness gates from the QA and Review records | Code | `readiness.md` | Release Manager |
| 3 | `plan` | Release plan with the commands to run, per the deployment target | Model + code checks | `release-plan.md` | Release Manager; Deployment operator |
| 4 | `provenance` | Verify what is being released against its source | Code | `provenance.md` | Release Manager |
| 5 | `config` | Configuration status | Code | `config-status.md` | Release Manager |
| 6 | `promote` | Run the approved commands only after the Release Manager authorizes them; never started by Run all | Person authorizes, code runs | `deployment-log.md` | Release Manager |
| 7 | `monitor` | Rollout health against the criteria | Code | `rollout-health.md` | Release Manager |
| 8 | `rollback` | Record or run a rollback when health fails | Code, person decides | `recovery-record.md` | Release Manager |
| 9 | `close` | Release history | Code | `release-history.md` | Release Manager |

**Open actions**
- Never run against a real cloud account: AWS (Lambda and aliases) was tested only with a stand-in `aws` program; only a local merge and tag has run for real. A live sandbox trial is still to be done.
- Not built: canary or weighted shifts, ECS, S3 and CloudFront, Beanstalk, CodeDeploy.
- An unsupported target is reported and warned about but does not block production (there is no way yet to record a specialist's sign-off); container image digests cannot be verified; a failed promotion is not rolled back automatically.
- Evaluation baseline: 100% on both cases, but both are request-drafting cases; the plan and promote steps are not evaluated.

---

## 6. After Release: where the work goes next

The **SRE agent** takes over the running service (service record, health, risks, incidents, gated remediation, recovery, review). Its incident review writes follow-up actions, and Work Intake's `import --sre-review` turns each into an issue tagged `sre:<incident>`, which starts the loop again at step 1 above. The wide section on the SRE stage and this loop is still to be written; the gaps (alerts that open incidents, linking recurring incidents, error budget feeding priorities) are listed in the README's Limits and in the SRE discussion.

## 7. Cross-cutting open actions

- **Evaluation:** the first baseline (17 cases x 3 runs, `haiku`) is saved; the agents to look at first are SRE (33% met), Work Intake and the Coder (50%).
- **Page:** the page has been verified in a browser for the older screens; the Metrics, Audit, Delegation and Users dialogs added later were only syntax-checked.
- **Email:** approval notices were tested only against a local stand-in mail server; a real SMTP trial needs an app password.
- **Single sign-on** and real monitoring or paging integration are not planned yet.
