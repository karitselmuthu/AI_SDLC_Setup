from test_web import app, new, web  # noqa: F401  (the web fixture and helper)


def _row(web, pid):
    return next(r for r in web("GET", "/api/projects")[1] if r["id"] == pid)


def test_the_overview_row_says_where_the_project_is_what_it_waits_on_and_what_it_cost(web):
    r = _row(web, new(web))
    assert [s["agent"] for s in r["stages"]] == ["triage", "architect", "coder", "qa", "review", "release", "sre"]
    states = {s["agent"]: s["state"] for s in r["stages"]}
    assert states["triage"] == "notreq"  # an existing project with no issues documents has nothing to sort
    assert states["architect"] == "todo" and r["current"].startswith("Architect · next: ")
    assert r["usd"] == 0 and r["budget"] is None and r["waiting"] == 0 and not r["completed"] and not r["released"]


def test_a_stage_with_a_draft_is_marked_as_needing_a_person_and_names_the_role(web, monkeypatch):
    pid = new(web)
    real = app.steps_status

    def fake(p, agent):
        st = real(p, agent)
        if agent == "architect":
            st[0] = dict(st[0], status="draft", roles=[dict(role="Account lead (fit, messaging)", approved=False)])
        return st

    monkeypatch.setattr(app, "steps_status", fake)
    r = _row(web, pid)
    assert {s["agent"]: s["state"] for s in r["stages"]}["architect"] == "needs"
    assert r["waiting"] == 1 and r["current"].endswith("waiting for Account lead")


def test_a_project_with_every_required_stage_approved_is_completed_and_released(web, monkeypatch):
    pid = new(web)
    monkeypatch.setattr(app, "steps_status", lambda p, agent: [dict(name="only", label="Only", status="approved", roles=[], ready=True, suggest="")])
    r = _row(web, pid)
    assert r["completed"] and r["released"] and r["done"] == r["total"] and r["current"] == "All stages approved"


def test_a_step_waiting_at_its_prompt_and_in_the_ledger_is_one_decision(web, monkeypatch):
    pid = new(web)
    real = app.steps_status

    def fake(p, agent):
        st = real(p, agent)
        if agent == "architect":
            st[0] = dict(st[0], status="draft", roles=[dict(role="Account lead (fit)", approved=False)])
        return st

    run = type("R", (), dict(agent="architect", step=real(pid, "architect")[0]["name"], state="awaiting", pending={"role": "Account lead (fit)"}))()
    monkeypatch.setattr(app, "steps_status", fake)
    monkeypatch.setattr(app.MANAGER, "of", lambda p: [run])
    assert _row(web, pid)["waiting"] == 1
    mine = [x for x in web("GET", "/api/inbox")[1] if x["project"] == pid]
    assert len(mine) == 1 and mine[0]["kind"] == "approve"


def test_a_project_can_be_hidden_and_shown_again_and_its_decisions_stay_visible(web, monkeypatch):
    pid = new(web)
    assert not _row(web, pid)["hidden"]
    assert web("POST", f"/api/projects/{pid}/settings", dict(hidden=True))[1]["hidden"] is True
    assert _row(web, pid)["hidden"]
    real = app.steps_status

    def fake(p, agent):
        st = real(p, agent)
        if agent == "architect":
            st[0] = dict(st[0], status="draft", roles=[dict(role="Account lead (fit)", approved=False)])
        return st

    monkeypatch.setattr(app, "steps_status", fake)
    assert any(x["project"] == pid for x in web("GET", "/api/inbox")[1])  # hiding a project never hides a decision waiting for a person
    monkeypatch.setattr(app, "steps_status", real)
    web("POST", f"/api/projects/{pid}/settings", dict(hidden=False))
    assert not _row(web, pid)["hidden"]


def test_a_project_can_leave_out_sre_and_the_totals_and_pipeline_follow(web):
    pid = web("POST", "/api/projects", dict(name="Live one", description="An existing running service with a backlog.", kind="existing"))[1]["id"]
    before = _row(web, pid)
    assert {s["agent"]: s["state"] for s in before["stages"]}["sre"] == "todo"
    web("POST", f"/api/projects/{pid}/settings", dict(not_needed=["sre"]))
    after = _row(web, pid)
    assert {s["agent"]: s["state"] for s in after["stages"]}["sre"] == "notreq" and after["total"] < before["total"]
    pl = {x["agent"]: x for x in web("GET", f"/api/projects/{pid}")[1]["pipeline"]}
    assert pl["sre"]["required"] is False and "not needing" in pl["sre"]["note"]
    assert web("POST", f"/api/projects/{pid}/settings", dict(not_needed=["coder"]))[0] == 400  # only Work Intake and SRE can be left out


def test_the_first_stage_is_shown_as_backlog_not_triage(web):
    pl = web("GET", f"/api/projects/{new(web)}")[1]["pipeline"]
    assert pl[0]["agent"] == "triage" and pl[0]["name"] == "Work Intake Agent"
