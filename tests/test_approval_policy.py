"""Approval tiers (sdlc/core.py) and the human wait-time metric (web/metrics.py)."""
import json
import pathlib
import time

import pytest

from sdlc import core
from web import app, metrics as M


@pytest.fixture
def run(tmp_path, monkeypatch):
    """A traced Coder run whose draft passes its checks, with the run record and audit log in tmp_path."""
    monkeypatch.setenv("SDLC_RUNS_LOG", str(tmp_path / "runs.jsonl"))
    monkeypatch.setenv("SDLC_WORKSPACE", str(tmp_path))
    monkeypatch.delenv("SDLC_AUTO_APPROVE", raising=False)
    monkeypatch.setenv("SDLC_RISK", "low")  # the policy as written; the risk tests below change it
    core.RUN.clear()
    core.RUN.update(id="r1", agent="coder", step="inspect", t0=time.time(), unmet=[])
    draft = tmp_path / "draft.md"
    draft.write_text("## Status\nDraft")
    yield draft
    core.RUN.clear()


def policy(tmp_path, monkeypatch, steps, rate=0.2):
    f = tmp_path / "policy.json"
    f.write_text(json.dumps(dict(sample_rate=rate, steps=steps)))
    monkeypatch.setenv("SDLC_APPROVAL_POLICY", str(f))


def sign(step, draft, asked):
    signed = []
    ok = core.sign(step, draft, ["Tech lead"], lambda role, actor: signed.append((role, actor)), lambda role: asked.append(role) or True)
    return ok, signed


def test_without_a_policy_a_person_is_asked(run, monkeypatch):
    monkeypatch.delenv("SDLC_APPROVAL_POLICY", raising=False)
    asked = []
    assert sign("inspect", run, asked)[0] and asked == ["Tech lead"]


def test_an_auto_step_with_passing_checks_advances_as_auto_policy(run, tmp_path, monkeypatch):
    policy(tmp_path, monkeypatch, {"coder:inspect": "auto"})
    asked = []
    ok, signed = sign("inspect", run, asked)
    assert ok and asked == [] and signed == [("Tech lead", "auto:policy")]
    rows = [json.loads(x) for x in (tmp_path / "runs.jsonl").read_text().splitlines()]
    assert any(r["event"] == "approval_asked" and r["source"] == "auto" and r["tier"] == "auto" for r in rows)


def test_a_decision_gate_asks_a_person_whatever_the_policy_says(run, tmp_path, monkeypatch):
    policy(tmp_path, monkeypatch, {"coder:handoff": "auto"})
    asked = []
    assert sign("handoff", run, asked)[0] and asked == ["Tech lead"]


def test_unmet_checks_never_advance_automatically_even_with_blocking_off(run, tmp_path, monkeypatch):
    policy(tmp_path, monkeypatch, {"coder:inspect": "auto"})
    monkeypatch.setenv("SDLC_BLOCK_UNMET", "0")
    core.RUN["unmet"] = ["a required section is missing"]
    asked = []
    assert sign("inspect", run, asked)[0] and asked == ["Tech lead"]


def test_a_sampled_step_goes_to_a_person_at_the_sample_rate(run, tmp_path, monkeypatch):
    policy(tmp_path, monkeypatch, {"coder:inspect": "sampled"}, rate=1.0)
    asked = []
    assert sign("inspect", run, asked)[0] and asked == ["Tech lead"]
    policy(tmp_path, monkeypatch, {"coder:inspect": "sampled"}, rate=0.0)
    asked = []
    ok, signed = sign("inspect", run, asked)
    assert ok and asked == [] and signed == [("Tech lead", "auto:policy")]


def test_a_stage_takes_the_strictest_tier_of_its_steps(run, tmp_path, monkeypatch):
    core.RUN["checked"] = {"inspect": True, "detect": True}
    policy(tmp_path, monkeypatch, {"coder:inspect": "auto"})  # detect is not listed, so it needs a person
    assert core.policy_tier(["inspect", "detect"]) == "human"
    policy(tmp_path, monkeypatch, {"coder:inspect": "auto", "coder:detect": "auto"})
    assert core.policy_tier(["inspect", "detect"]) == "auto"


@pytest.mark.parametrize("body", ["not json", json.dumps(dict(steps={"coder:inspect": "maybe"})), json.dumps(dict(sample_rate=2, steps={}))])
def test_a_broken_policy_stops_instead_of_approving(run, tmp_path, monkeypatch, body):
    f = tmp_path / "policy.json"
    f.write_text(body)
    monkeypatch.setenv("SDLC_APPROVAL_POLICY", str(f))
    with pytest.raises(SystemExit, match="SDLC_APPROVAL_POLICY"):
        core.policy_tier(["inspect"])


def test_the_shipped_policy_names_real_steps_and_no_decision_gate():
    import importlib
    shipped = json.loads((core.ROOT / "docs" / "approval-policy.json").read_text())["steps"]
    steps = {f"{a}:{s}" for a in ("triage", "architect", "coder", "qa", "review", "release", "sre") for s in importlib.import_module(f"agents.{a}.agent").STEPS}
    assert set(shipped) <= steps and not set(shipped) & core.DECISION_GATES and core.DECISION_GATES <= steps


def test_wait_for_a_person_is_timed_per_gate_and_automatic_approvals_are_only_counted(tmp_path, monkeypatch):
    monkeypatch.setenv("SDLC_ALERT_MIN_RUNS", "1")
    monkeypatch.setenv("SDLC_ALERT_WAIT_SECS", "3600")
    ev = [dict(event="start", t="2026-12-08T09:00:00"),
          dict(event="approval_requested", t="2026-12-08T09:00:00", role="Tech lead (SEPARATION OF DUTIES: x already approved another role of this step; a different person must answer)"),
          dict(event="approval_asked", t="2026-12-08T11:00:00", role="Tech lead (SEPARATION OF DUTIES: x already approved another role of this step; a different person must answer)", source="page"),
          dict(event="approval_requested", t="2026-12-08T11:00:00", role="QA lead"),
          dict(event="approval_asked", t="2026-12-08T11:00:00", role="QA lead", source="auto"),
          dict(event="end", outcome="completed", secs=7200)]
    f = tmp_path / "runs.jsonl"
    f.write_text("\n".join(json.dumps(dict(run="r1", agent="qa", step="scope", **e)) for e in ev))
    now = time.mktime(time.strptime("2026-12-08T12:00:00", "%Y-%m-%dT%H:%M:%S"))
    m = M.compute(M.read_runs(f, "p"), days=7, now=now)
    assert m["gates"] == [dict(agent="qa", step="scope", gate="Tech lead", answers=1, p50=7200.0, p95=7200.0, longest=7200.0, total=7200.0)]
    assert (m["total"]["human_waits"], m["total"]["auto_approvals"]) == (1, 1)
    assert any("wait for a person 2.0 h" in a["text"] for a in m["alerts"])


def test_the_policy_is_opt_in_per_project_and_reaches_the_run(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "PROJECTS", pathlib.Path(tmp_path))
    project = app.create(dict(name="Policy project", description="A project that uses the approval policy for its drafts."))
    assert not project.get("approval_policy")
    with pytest.raises(ValueError, match="true or false"):
        app.settings(project["id"], dict(approval_policy="yes"))
    assert app.settings(project["id"], dict(approval_policy=True))["approval_policy"] is True
    assert app.APPROVAL_POLICY.is_file()


# ---- delivery risk (Work Intake) ---------------------------------------------------------------------------------------------------------------------------------

def issue(**kw):
    return dict(dict(id="I1", title="Change something", description="", scope="", acceptance=[], risk=""), **kw)


def test_work_intake_risk_rules_and_a_stated_risk_can_only_raise_it():
    from agents.triage import agent as T
    assert T.risk(issue(title="Add payment retries to checkout"))[0] == "high"
    assert T.risk(issue(title="Fix typos in the README"))[0] == "low"
    assert T.risk(issue(title="Show the order count on the dashboard")) == ("medium", "no high- or low-risk words")
    assert T.risk(issue(title="Update the README sign-in section"))[0] == "high"  # a high-risk word wins over a low-risk one
    assert T.risk(issue(title="Fix typos in the README", risk="High")) == ("high", "stated as high")
    assert T.risk(issue(title="Add payment retries", risk="low"))[0] == "high"  # a stated risk never lowers the tier
    assert T.risk({k: v for k, v in issue(title="Fix typos").items() if k != "risk"})[0] == "low"  # issues imported before the field existed


def test_high_risk_asks_a_person_for_every_step(run, tmp_path, monkeypatch):
    policy(tmp_path, monkeypatch, {"coder:inspect": "auto"})
    monkeypatch.setenv("SDLC_RISK", "high")
    asked = []
    assert sign("inspect", run, asked)[0] and asked == ["Tech lead"]


def test_medium_risk_samples_auto_steps_and_is_the_default(run, tmp_path, monkeypatch):
    policy(tmp_path, monkeypatch, {"coder:inspect": "auto"}, rate=1.0)
    monkeypatch.delenv("SDLC_RISK")
    asked = []
    assert sign("inspect", run, asked)[0] and asked == ["Tech lead"]  # unset is medium: auto became sampled, and the sample drew a person
    policy(tmp_path, monkeypatch, {"coder:inspect": "auto"}, rate=0.0)
    monkeypatch.setenv("SDLC_RISK", "medium")
    asked = []
    ok, signed = sign("inspect", run, asked)
    assert ok and asked == [] and signed == [("Tech lead", "auto:policy")]
    rows = [json.loads(x) for x in (tmp_path / "runs.jsonl").read_text().splitlines()]
    assert [r["tier"], r["risk"]] == ["sampled", "medium"] if (r := [x for x in rows if x["event"] == "approval_asked"][-1]) else False


def test_an_unknown_risk_stops_the_run(run, tmp_path, monkeypatch):
    policy(tmp_path, monkeypatch, {"coder:inspect": "auto"})
    monkeypatch.setenv("SDLC_RISK", "tiny")
    core.RUN["checked"] = {"inspect": True}
    with pytest.raises(SystemExit, match="SDLC_RISK"):
        core.policy_tier(["inspect"])


def test_the_page_passes_the_approved_scope_risk_to_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "PROJECTS", pathlib.Path(tmp_path))
    pid = app.create(dict(name="Risky project", description="A project whose approved scope records a delivery risk."))["id"]
    briefs = app.pdir(pid) / "triage" / "briefs"
    briefs.mkdir(parents=True)
    (briefs / "approved-scope.json").write_text(json.dumps(dict(start_now=["I1"], risk="high")))
    status = []
    monkeypatch.setattr(app, "steps_status", lambda p, agent: status)
    assert app.scope_risk(pid) == ""  # the scope is not approved yet
    status.append(dict(name="scope", status="approved"))
    assert app.scope_risk(pid) == "high"


# ---- ticket slicing (Work Intake scope) --------------------------------------------------------------------------------------------------------------------------

def test_a_large_issue_is_split_into_balanced_ordered_tickets_with_every_criterion_once():
    from agents.triage import agent as T
    small = issue(id="I1", acceptance=["a1", "a2", "a3"], dependencies=["I0"], source="x.md", requester="Ann")
    assert [(t["id"], t["criteria"], t["depends_on"]) for t in T.slices(small, ("low", "r"))] == [("I1", 3, ["I0"])]
    big = dict(small, acceptance=[f"criterion {n}" for n in range(1, 10)])  # 9 criteria: three tickets of 3
    parts = T.slices(big, ("high", "mentions 'payment'"))
    assert [(t["id"], t["criteria"], t["depends_on"]) for t in parts] == [("I1.1", 3, ["I0"]), ("I1.2", 3, ["I0", "I1.1"]), ("I1.3", 3, ["I0", "I1.2"])]
    texts = [t["text"] for t in parts]
    assert all(sum(f". criterion {n}\n" in x or x.rstrip().endswith(f". criterion {n}") for x in texts) == 1 for n in range(1, 10))
    assert "(part 2 of 3)" in texts[1] and "A criterion of another part: criterion 1" in texts[1] and "## Risk\nhigh (mentions 'payment')" in texts[1]
    assert [t["criteria"] for t in T.slices(dict(small, acceptance=list("abcdef")), ("low", ""))] == [3, 3]  # 6 criteria: 3 and 3, not 4 and 2


def test_the_page_uses_only_an_unchanged_ticket_of_the_approved_scope(tmp_path, monkeypatch):
    import hashlib
    monkeypatch.setattr(app, "PROJECTS", pathlib.Path(tmp_path))
    pid = app.create(dict(name="Sliced project", description="A project whose approved scope was split into Coder tickets."))["id"]
    briefs = app.pdir(pid) / "triage" / "briefs"
    (briefs / "tickets").mkdir(parents=True)
    body = "# I1.1: Change something (part 1 of 2)\n\n## Acceptance criteria\n1. a\n"
    (briefs / "tickets" / "I1.1.md").write_text(body)
    sha = hashlib.sha256(body.encode()).hexdigest()
    (briefs / "approved-scope.md").write_text(f"| I1.1 | I1 | 1 | none | `{sha[:16]}` |\n")
    (briefs / "approved-scope.json").write_text(json.dumps(dict(risk="low", tickets=[dict(id="I1.1", issue="I1", part=1, parts=2, depends_on=[], criteria=1, sha256=sha, file="tickets/I1.1.md")])))
    status = [dict(name="scope", status="approved")]
    monkeypatch.setattr(app, "steps_status", lambda p, agent: status)
    assert [(t["id"], t["current"]) for t in app.scope_tickets(pid)] == [("I1.1", True)]
    assert app.settings(pid, dict(ticket_from_scope="I1.1"))["ticket_id"] == "I1.1"
    assert (app.pdir(pid) / "inputs" / "ticket.md").read_text() == body
    with pytest.raises(ValueError, match="not a ticket"):
        app.settings(pid, dict(ticket_from_scope="I9"))
    (briefs / "tickets" / "I1.1.md").write_text(body + "2. something added later\n")
    assert app.scope_tickets(pid)[0]["current"] is False
    with pytest.raises(ValueError, match="changed after the scope was approved"):
        app.settings(pid, dict(ticket_from_scope="I1.1"))
    status.clear()  # not approved: no tickets offered
    assert app.scope_tickets(pid) == []
