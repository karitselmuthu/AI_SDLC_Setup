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
