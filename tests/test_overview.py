import json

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


# ---- choosing which agents to run, and the inputs they need -------------------------------------------------------------------

def _inputs(web, pid):
    return web("GET", f"/api/projects/{pid}")[1]["inputs"]


def test_every_agent_lists_what_it_needs_and_what_is_missing(web):
    pid = new(web)
    inp = _inputs(web, pid)
    assert inp["selection"] is None
    by = {a["agent"]: {i["key"]: i for i in a["inputs"]} for a in inp["agents"]}
    assert by["coder"]["repo"]["status"] == "missing" and by["coder"]["checks"]["status"] == "optional"
    assert by["architect"]["scope"]["supplied_by"] == "triage"


def test_choosing_agents_is_stored_validated_and_leaves_the_others_out(web):
    pid = new(web)
    assert web("POST", f"/api/projects/{pid}/settings", dict(run_agents=[]))[0] == 400
    assert web("POST", f"/api/projects/{pid}/settings", dict(run_agents=["nope"]))[0] == 400
    assert web("POST", f"/api/projects/{pid}/settings", dict(run_agents=["review", "qa"]))[1]["run_agents"] == ["qa", "review"]
    inp = _inputs(web, pid)
    assert [a["agent"] for a in inp["agents"]] == ["qa", "review"] and inp["first"] == "qa"
    assert "Not in this run" in {x["agent"]: x for x in web("GET", f"/api/projects/{pid}")[1]["pipeline"]}["coder"]["note"]
    assert web("POST", f"/api/projects/{pid}/settings", dict(run_agents=None))[1]["run_agents"] is None


def test_a_run_lists_every_missing_input_at_once_and_does_not_start(web):
    pid = new(web)
    code, body = web("POST", f"/api/projects/{pid}/run-everything", dict(agents=["qa"]))
    assert code == 400 and "repository" in body["error"].lower() and "ticket" in body["error"].lower()
    assert pid not in app.MANAGER.everything
    assert web("POST", f"/api/projects/{pid}/run-everything", dict(agents=["bogus"]))[0] == 400


def test_an_input_an_earlier_chosen_agent_supplies_is_not_called_missing(web):
    pid = new(web)
    web("POST", f"/api/projects/{pid}/settings", dict(run_agents=["coder", "qa"]))
    qa = {i["key"]: i for a in _inputs(web, pid)["agents"] if a["agent"] == "qa" for i in a["inputs"]}
    assert qa["change"]["status"] == "supplied by Coding Agent in this run"


def test_running_one_agent_checks_only_that_agents_inputs_and_leaves_the_stored_choice_alone(web, monkeypatch):
    pid = new(web)
    seen = {}
    monkeypatch.setattr(app.MANAGER, "advance", lambda p: seen.setdefault("only", app.MANAGER.only.get(p)) and "")  # never start a real step
    web("POST", f"/api/projects/{pid}/settings", dict(run_agents=["qa", "review"]))
    code, body = web("POST", f"/api/projects/{pid}/run-everything", dict(agents=["release"]))
    assert code == 400 and "release request" in body["error"].lower() and "ticket" not in body["error"].lower() and not seen
    assert web("GET", f"/api/projects/{pid}")[1]["project"]["run_agents"] == ["qa", "review"]
    web("POST", f"/api/projects/{pid}/docs", dict(name="rel.md", kind="release", text="Release request."))
    web("POST", f"/api/projects/{pid}/settings", dict(repo=str(app.ROOT)))
    assert web("POST", f"/api/projects/{pid}/run-everything", dict(agents=["release"]))[0] == 200
    assert seen["only"] == ["release"]


def test_a_starting_point_sets_which_agents_the_project_runs(web):
    mk = lambda preset: web("POST", "/api/projects", dict(name="P", description="A project with a preset.", preset=preset))
    assert mk("full")[1]["run_agents"] is None
    pid = mk("repo")[1]["id"]
    assert web("GET", f"/api/projects/{pid}")[1]["project"]["run_agents"] == ["qa"]
    assert [a["agent"] for a in _inputs(web, pid)["agents"]] == ["qa"]
    assert mk("nope")[0] == 400


def test_leaving_agents_out_of_the_run_changes_the_overview_totals_and_stages(web):
    pid = new(web)
    before = _row(web, pid)
    web("POST", f"/api/projects/{pid}/settings", dict(run_agents=["qa"]))
    after = _row(web, pid)
    assert after["total"] < before["total"] and {s["agent"]: s["state"] for s in after["stages"]}["coder"] == "notreq"


def test_the_container_option_is_stored_and_adds_the_flag_to_qa_execute(web, tmp_path):
    pid = new(web)
    assert web("POST", f"/api/projects/{pid}/settings", dict(qa_container=True))[1]["qa_container"] is True
    p = app.load(pid)
    p["repo"] = str(tmp_path)
    assert "--container" in app.step_args_rest(p, "qa", "execute", app.pdir(pid), [], [])
    p["qa_container"] = False
    assert "--container" not in app.step_args_rest(p, "qa", "execute", app.pdir(pid), [], [])


def _spend(pid, usd, calls=1):
    f = app.pdir(pid) / "usage.jsonl"
    with f.open("a") as h:
        for _ in range(calls):
            h.write(json.dumps(dict(t="2026-12-06T00:00:00", agent="qa", step="qa:scope", input=10, cache_write=0, cache_read=90, output=50, usd=usd, secs=1)) + "\n")


def test_the_cost_of_this_run_is_what_was_spent_since_it_began(web, monkeypatch):
    pid = new(web)
    assert web("GET", f"/api/projects/{pid}")[1]["run_cost"] is None
    _spend(pid, 0.5)  # spent before this run: must not count
    monkeypatch.setattr(app.MANAGER, "start", lambda *a, **k: None)
    assert web("POST", f"/api/projects/{pid}/run", dict(agent="qa", step="scope"))[0] == 200
    assert web("GET", f"/api/projects/{pid}")[1]["run_cost"] == dict(calls=0, tokens_in=0, tokens_out=0, usd=0)
    _spend(pid, 0.25, calls=2)
    assert web("GET", f"/api/projects/{pid}")[1]["run_cost"] == dict(calls=2, tokens_in=200, tokens_out=100, usd=0.5)


def test_a_step_started_inside_run_everything_keeps_the_runs_start_and_a_new_run_resets_it(web, monkeypatch):
    pid = new(web)
    monkeypatch.setattr(app.MANAGER, "start", lambda *a, **k: None)
    app.MANAGER.base[pid] = dict(calls=0, tokens_in=0, tokens_out=0, usd=0)
    app.MANAGER.everything[pid] = ""  # Run everything is going
    _spend(pid, 0.1)
    web("POST", f"/api/projects/{pid}/run", dict(agent="qa", step="scope"))
    assert web("GET", f"/api/projects/{pid}")[1]["run_cost"]["usd"] == 0.1
    app.MANAGER.everything[pid] = "Stopped"  # the chain ended: the next run starts a fresh count
    web("POST", f"/api/projects/{pid}/run", dict(agent="qa", step="scope"))
    assert web("GET", f"/api/projects/{pid}")[1]["run_cost"]["usd"] == 0


def test_the_page_has_the_per_agent_cost_table_for_the_selected_agents(web):
    page = open(app.ROOT / "web" / "index.html").read()
    assert 'id="selCost"' in page and "function drawSelCost" in page and "Tokens in" in page.split("function drawSelCost")[1][:900]


def test_the_release_preview_runs_the_agents_dry_run_in_the_project_workspace_and_needs_a_repository(web, monkeypatch, tmp_path):
    pid = new(web)
    code, body = web("POST", f"/api/projects/{pid}/release-preview", {})
    assert code == 400 and "repository" in body["error"].lower()
    q = app.load(pid)
    q["repo"] = str(tmp_path)  # set directly: the settings call only accepts a real git repository
    app.save(pid, q)
    seen = {}

    def fake(cmd, **kw):
        seen.update(cmd=cmd, env=kw["env"], cwd=kw["cwd"])
        return type("R", (), dict(returncode=0, stdout="DRY RUN: nothing was run, authorized or recorded.\n", stderr=""))()

    monkeypatch.setattr(app.subprocess, "run", fake)
    code, body = web("POST", f"/api/projects/{pid}/release-preview", {})
    assert code == 200 and body["ok"] and "DRY RUN" in body["text"]
    assert seen["cmd"][-4:] == ["promote", "--dry-run", "--repo", str(tmp_path)]
    assert seen["env"]["SDLC_WORKSPACE"] == str(app.pdir(pid))


def test_a_deployment_profile_document_is_accepted_and_passed_to_the_plan_step(web, tmp_path):
    pid = new(web)
    assert web("POST", f"/api/projects/{pid}/docs", dict(name="profile.json", kind="profile", text='{"service": "docker"}'))[0] == 200
    p = app.load(pid)
    p["repo"] = str(tmp_path)
    args = app.step_args_rest(p, "release", "plan", app.pdir(pid), [], [])
    assert "--profile" in args and args[args.index("--profile") + 1].endswith("profile.json")
    web("POST", f"/api/projects/{pid}/settings", dict(run_agents=["release"]))
    rel = {i["key"]: i for a in web("GET", f"/api/projects/{pid}")[1]["inputs"]["agents"] if a["agent"] == "release" for i in a["inputs"]}
    assert rel["aws"]["status"] == "provided"  # a deployment profile counts as the optional profile input


def _write_run(pid, rows):
    (app.PROJECTS / pid / "runs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))


def test_the_page_shows_the_run_records_one_line_per_step_run_newest_first(web):
    pid = new(web)
    assert web("GET", f"/api/projects/{pid}")[1]["records"] == []
    base = dict(agent="architect", step="design")
    _write_run(pid, [
        dict(base, run="a", t="2026-12-07T10:00:00", event="start", prompt_version="abc", inputs=[{}, {}], instruction_like_lines=1),
        dict(base, run="a", t="2026-12-07T10:00:05", event="model_call", usd=0.25),
        dict(base, run="a", t="2026-12-07T10:00:06", event="check_failed"), dict(base, run="a", t="2026-12-07T10:00:06", event="repair"),
        dict(base, run="a", t="2026-12-07T10:00:09", event="model_call", usd=0.5), dict(base, run="a", t="2026-12-07T10:00:10", event="model_call_retry"),
        dict(base, run="a", t="2026-12-07T10:00:11", event="completion", met=False, unmet=["R-002 is missing"], sections_missing=["risks"]),
        dict(base, run="a", t="2026-12-07T10:00:12", event="approval_asked", approved=True), dict(base, run="a", t="2026-12-07T10:00:13", event="approval_asked", approved=False),
        dict(base, run="a", t="2026-12-07T10:00:14", event="run_budget_stop"), dict(base, run="a", t="2026-12-07T10:00:15", event="end", outcome="completed", secs=15),
        dict(agent="qa", step="scope", run="b", t="2026-12-07T11:00:00", event="start", prompt_version="x", inputs=[], instruction_like_lines=0),
    ])
    recs = web("GET", f"/api/projects/{pid}")[1]["records"]
    assert [r["run"] for r in recs] == ["b", "a"] and recs[0]["outcome"] == "running or interrupted"
    a = recs[1]
    assert (a["calls"], a["usd"], a["repairs"], a["check_failures"], a["retries"], a["approvals"], a["refused"], a["inputs"], a["flagged"]) == (2, 0.75, 1, 1, 1, 1, 1, 2, 1)
    assert a["completion"] == dict(met=False, unmet=["R-002 is missing"], sections_missing=["risks"]) and a["stops"] == ["run_budget_stop"] and a["outcome"] == "completed" and a["secs"] == 15


def test_a_damaged_run_line_is_ignored_not_fatal(web):
    pid = new(web)
    (app.PROJECTS / pid / "runs.jsonl").write_text('not json\n{"run":"z","agent":"qa","step":"s","t":"2026-12-07T09:00:00","event":"end","outcome":"completed","secs":1}\n')
    assert [r["run"] for r in web("GET", f"/api/projects/{pid}")[1]["records"]] == ["z"]


def test_the_page_has_the_run_records_panel():
    html = (app.ROOT / "web" / "index.html").read_text()
    assert 'id="recCard"' in html and "function drawRecords" in html and "drawRecords();" in html


class _Stdin:
    def __init__(self):
        self.sent = b""

    def write(self, b):
        self.sent += b

    def flush(self):
        pass


def _run_waiting(pid, role):
    r = object.__new__(app.Run)
    r.pid, r.pending, r.log, r.state, r.buf, r.proc = pid, dict(role=role), [], "awaiting", "", type("P", (), {"stdin": _Stdin()})()
    return r


def test_a_blocked_prompt_cannot_be_approved_from_the_page_but_can_be_sent_back(web):
    pid = new(web)
    r = _run_waiting(pid, "BLOCKED: checks not met (R-002 is missing). Approval is not possible; send it back")
    try:
        r.respond("y", "", "page", "Ann")
        raise AssertionError("approval of a blocked draft must be refused")
    except ValueError as e:
        assert "blocked" in str(e).lower()
    assert r.proc.stdin.sent == b"" and r.pending is not None
    r.respond("n", "add R-002", "page", "Ann")
    assert r.proc.stdin.sent == b"n\nadd R-002\n"


def test_the_name_given_on_the_page_is_written_beside_the_answer_and_an_operator_is_always_the_operator(web):
    pid = new(web)
    r = _run_waiting(pid, "Lead architect")
    r.respond("y", "", "page", "  Ann   Smith ")
    assert json.loads((app.PROJECTS / pid / "approver.json").read_text()) == dict(name="Ann Smith", source="page")
    r = _run_waiting(pid, "Lead architect")
    r.respond("y", "", "page", "")
    assert json.loads((app.PROJECTS / pid / "approver.json").read_text())["name"] == "page"
    r = _run_waiting(pid, "Lead architect")
    r.respond("y", "", "operator", "Someone Else")
    assert json.loads((app.PROJECTS / pid / "approver.json").read_text()) == dict(name="operator", source="operator")


def test_the_answer_log_names_the_person_for_a_page_answer_and_not_for_an_operator(web):
    pid = new(web)
    run = type("R", (), {"agent": "architect", "step": "design"})()
    app.record_answer(pid, run, "Lead architect", "y", "page", "Ann")
    app.record_answer(pid, run, "Lead architect", "y", "operator", "Forged Name")
    rows = [json.loads(x) for x in (app.PROJECTS / pid / "answers.log").read_text().splitlines()]
    assert rows[0]["approver"] == "Ann" and "approver" not in rows[1]


def test_the_page_asks_for_a_name_and_shows_the_block_and_the_separation_notices():
    html = (app.ROOT / "web" / "index.html").read_text()
    assert "Approval is blocked" in html and "SEPARATION OF DUTIES" in html and "approver:who.value.trim()" in html and "disabled:blocked" in html
