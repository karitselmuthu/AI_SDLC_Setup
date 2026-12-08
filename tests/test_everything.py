import pytest

from test_web import app, awaiting, new, step, view, wait, web  # noqa: F401  (the web fixture and helpers)


def _m(monkeypatch, status, kind="existing", docs=()):
    """A Manager whose stages have the given step statuses: {agent: [(step, status, ready)]}. start() only records."""
    monkeypatch.setattr(app, "load", lambda pid: dict(kind=kind, docs=[dict(kind=k) for k in docs]))
    monkeypatch.setattr(app, "steps_status", lambda pid, agent: [dict(name=n, status=s, ready=r, suggest="") for n, s, r in status.get(agent, [("only", "approved", True)])])
    m = app.Manager()
    started = []
    monkeypatch.setattr(m, "start", lambda pid, agent, step, auto=False, recheck=None: started.append((agent, step, auto)))
    return m, started


def test_it_starts_the_first_stage_that_is_not_finished_and_skips_triage_without_issues(monkeypatch):
    m, started = _m(monkeypatch, {"triage": [("import", "todo", True)], "architect": [("qualify", "approved", True), ("discover", "todo", True)]})
    assert m.advance("p") == "" and started == [("architect", "discover", True)]  # no issues were added, so triage is not run
    m, started = _m(monkeypatch, {"triage": [("import", "todo", True)]}, docs=["issues"])
    assert m.advance("p") == "" and started == [("triage", "import", True)]


def test_it_moves_on_to_the_next_stage_when_one_is_approved(monkeypatch):
    m, started = _m(monkeypatch, {"coder": [("detect", "approved", True)], "qa": [("scope", "todo", True)]})
    m.advance("p")
    assert started == [("qa", "scope", True)]


def test_it_never_starts_a_promotion_and_says_why(monkeypatch):
    m, started = _m(monkeypatch, {"release": [("readiness", "approved", True), ("promote", "todo", True)]})
    note = m.advance("p")
    assert started == [] and "Stopped before promote" in note and "never started automatically" in note


def test_it_stops_and_says_what_is_missing_instead_of_guessing(monkeypatch):
    m, started = _m(monkeypatch, {"coder": [("detect", "todo", False)]})
    assert started == [] and "waiting on an earlier one or on a person" in m.advance("p")
    m, _ = _m(monkeypatch, {"coder": [("detect", "todo", True)]})
    monkeypatch.setattr(m, "start", lambda *a, **k: (_ for _ in ()).throw(ValueError("Set the repository first.")))
    assert "Set the repository first." in m.advance("p")


def test_a_new_project_does_not_run_the_stages_it_marks_optional(monkeypatch):
    m, started = _m(monkeypatch, {"triage": [("import", "todo", True)], "architect": [("qualify", "approved", True)], "coder": [("detect", "approved", True)],
                                  "qa": [("scope", "approved", True)], "review": [("context", "approved", True)], "release": [("request", "approved", True)]},
                    kind="new", docs=["issues"])
    assert m.advance("p") == "Everything up to promotion is approved." and started == []


def test_the_chain_goes_on_to_the_next_stage_when_a_stage_ends_and_stops_when_a_step_fails(monkeypatch):
    m, started = _m(monkeypatch, {"architect": [("handoff", "approved", True)], "coder": [("detect", "todo", True)]})
    m.everything["p"] = ""
    monkeypatch.setattr(app, "next_step", lambda pid, agent: None if agent == "architect" else "detect")  # the stage that just ended has no step left
    run = type("R", (), dict(pid="p", agent="architect", step="handoff", state="done", auto=True, recheck=None, lock=None))()
    m.runs["p"] = [run]
    m.finished(run)
    assert started == [("coder", "detect", True)] and m.everything["p"] == ""
    run.state = "failed"
    m.finished(run)
    assert m.everything["p"] == "Stopped: architect handoff failed."


def test_run_everything_chains_steps_through_the_page_and_stop_ends_it(web):
    pid = new(web)
    st, r = web("POST", f"/api/projects/{pid}/run-everything", {})
    assert st == 200 and r == {"note": ""}
    v = awaiting(web, pid)
    assert v["run"]["step"] == "qualify" and v["run"]["auto"] is True and v["everything"] == ""
    assert web("POST", f"/api/projects/{pid}/respond", dict(answer="y"))[0] == 200
    v = wait(lambda: (lambda v: v if v["run"]["step"] == "discover" and v["run"]["state"] == "awaiting" else None)(view(web, pid)))  # started by itself
    assert step(v, "architect", "qualify")["status"] == "approved"
    web("POST", f"/api/projects/{pid}/stop", {})
    wait(lambda: view(web, pid)["run"]["state"] == "stopped")
    assert view(web, pid)["everything"] is None
    assert web("POST", f"/api/projects/{pid}/run-everything", {})[0] == 200  # nothing is running now, so it starts again
    assert web("POST", f"/api/projects/{pid}/run-everything", {})[0] == 400  # a second press while a step is running is refused


def test_a_model_can_be_chosen_for_an_agent_whose_name_has_a_hyphen(monkeypatch):
    from sdlc import core
    monkeypatch.setenv("SDLC_MODEL_CODER_EDIT", "haiku")
    monkeypatch.delenv("SDLC_MODEL", raising=False)
    seen = {}

    class R:
        stdout = '{"result": "ok"}'

    monkeypatch.setattr(core.subprocess, "run", lambda cmd, **k: seen.setdefault("cmd", cmd) and R())
    monkeypatch.setattr(core, "record", lambda *a: None)
    monkeypatch.setitem(core.AGENTS, "coder-edit", dict(role="r", tools="Read"))
    core.sessions.pop("coder-edit", None)
    core.ask("coder-edit", "hi")
    assert seen["cmd"][seen["cmd"].index("--model") + 1] == "haiku"


def test_a_pause_inside_a_stage_is_reported_on_the_page_and_not_only_in_the_log(monkeypatch):
    m, started = _m(monkeypatch, {"architect": [("discover", "approved", True), ("assess", "todo", True)]})
    monkeypatch.setattr(app, "next_step", lambda pid, agent: "assess")
    monkeypatch.setattr(app, "steps_status", lambda pid, agent: [dict(name="assess", status="todo", ready=True, suggest="Only 86 words, so it could only say Not stated.")])
    m.everything["p"] = ""
    run = type("R", (), dict(pid="p", agent="architect", step="discover", state="done", auto=True, recheck=None, lock=None, log=[]))()
    m.runs["p"] = [run]
    m.finished(run)
    assert started == [] and "Paused before architect step assess" in m.everything["p"]
    monkeypatch.setattr(app, "steps_status", lambda pid, agent: [dict(name="assess", status="todo", ready=True, suggest="")])
    monkeypatch.setattr(m, "start", lambda *a, **k: (_ for _ in ()).throw(ValueError("Set the repository first.")))
    m.finished(run)
    assert m.everything["p"] == "Stopped before architect step assess: Set the repository first."
