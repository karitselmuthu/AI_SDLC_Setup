"""The evaluation harness (evals/run.py): cases are run through the real command-line agent, scored from the run record, and compared per prompt version and model."""
import importlib.util
import json
import pathlib
import subprocess

SPEC = importlib.util.spec_from_file_location("evals_run", pathlib.Path(__file__).resolve().parents[1] / "evals" / "run.py")
E = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(E)


REAL_RUN = subprocess.run


def fake_agent(monkeypatch, events, seen):
    def run(cmd, **kw):
        if cmd[0] == "git":
            return REAL_RUN(cmd, **kw)  # the scratch repository is real; only the agent is replaced
        seen.append((cmd, kw))
        ws = pathlib.Path(kw["env"]["SDLC_WORKSPACE"])
        (ws / "runs.jsonl").write_text("".join(json.dumps(dict(run="r", **e)) + "\n" for e in events))
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
    monkeypatch.setattr(E.subprocess, "run", run)


GOOD = [dict(event="start", prompt_version="abc123", model="haiku"), dict(event="model_call", usd=0.02), dict(event="completion", met=True, unmet=[], sections_missing=[]), dict(event="end", outcome="completed")]
BAD = [dict(event="start", prompt_version="abc123", model="haiku"), dict(event="model_call", usd=0.02), dict(event="check_failed"), dict(event="repair"), dict(event="model_call", usd=0.03),
       dict(event="completion", met=False, unmet=["x"], sections_missing=["a", "b"]), dict(event="end", outcome="completed")]


def test_a_case_runs_the_real_agent_in_a_scratch_workspace_with_its_files_and_inputs(monkeypatch):
    seen = []
    fake_agent(monkeypatch, GOOD, seen)
    r = E.run_case(dict(id="c1", agent="architect", step="design", files={"briefs/requirements.md": "R-001"}, inputs={"rfp.md": "docs/architect/samples/rfp.md"}), "haiku")
    cmd, kw = seen[0]
    ws = pathlib.Path(kw["env"]["SDLC_WORKSPACE"])
    assert cmd[1].endswith("agents/architect/agent.py") and cmd[2] == "design" and cmd[3] == str(ws / "inputs" / "rfp.md") and (ws / "architect" / "briefs" / "requirements.md").read_text() == "R-001"
    assert kw["env"]["SDLC_MODEL_ARCHITECT"] == "haiku" and kw["input"].startswith("y\n") and kw["env"]["SDLC_RUNS_LOG"] == str(ws / "runs.jsonl")
    assert pathlib.Path(kw["cwd"]) == ws  # the CLI must not load the source repo's project auto-memory
    assert kw["env"]["SDLC_BLOCK_UNMET"] == "0" and kw["env"]["SDLC_SEPARATION"] == "0"
    assert kw["env"]["SDLC_EVAL_DIAGNOSTICS"] == str(ws / "diagnostics")
    assert (r["repair_needed"], r["final_met"], r["calls"], r["usd"], r["prompt_version"], r["outcome"]) == (False, True, 1, 0.02, "abc123", "completed")


def test_a_failed_first_draft_and_unmet_checks_are_scored_as_such(monkeypatch):
    fake_agent(monkeypatch, BAD, [])
    r = E.run_case(dict(id="c2", agent="architect", step="qualify"))
    assert (r["repair_needed"], r["repairs"], r["final_met"], r["calls"], r["usd"], r["sections_missing"]) == (True, 1, False, 2, 0.05, 2)


def test_a_run_with_no_record_is_reported_not_hidden(monkeypatch):
    monkeypatch.setattr(E.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, stdout="", stderr="boom"))
    r = E.run_case(dict(id="c3", agent="architect", step="qualify"))
    assert r["outcome"] == "no record" and r["final_met"] is False and r["calls"] == 0


def test_compare_groups_by_agent_prompt_version_and_model(tmp_path):
    f = tmp_path / "results.jsonl"
    row = lambda pv, model, repair, met, usd: json.dumps(dict(agent="architect", prompt_version=pv, model=model, repair_needed=repair, final_met=met, calls=2, usd=usd))
    f.write_text("\n".join([row("old", "haiku", True, False, 0.1), row("old", "haiku", False, True, 0.2), row("new", "haiku", False, True, 0.1)]) + "\n")
    out = E.compare(f)
    assert "old" in out and "new" in out
    old = next(line for line in out.splitlines() if " old " in line)
    assert "1/2" in old and "0.150" in old
    assert E.compare(tmp_path / "none.jsonl").startswith("No results yet")


def test_the_shipped_cases_are_well_formed_and_point_at_real_files():
    root = pathlib.Path(__file__).resolve().parents[1]
    cases = json.loads((root / "evals" / "cases.json").read_text())
    assert cases and len({c["id"] for c in cases}) == len(cases)
    for c in cases:
        assert (root / "agents" / c["agent"] / "agent.py").exists() and c["step"]
        assert all((root / src).exists() for src in c.get("inputs", {}).values())


def test_a_case_can_run_earlier_steps_with_documents_and_a_scratch_repo_and_scores_only_the_last(monkeypatch):
    seen = []
    fake_agent(monkeypatch, GOOD, seen)
    case = dict(id="c4", agent="review", step="security", repo=dict(files={"a.py": "x = 1\n"}, changes={"a.py": "x = 2\n"}), args=["--repo", "{repo}"],
                before=[dict(step="context", docs={"ticket.md": "AC1"}, args=["--repo", "{repo}"])], docs={})
    r = E.run_case(case)
    assert [c[0][2] for c in seen] == ["context", "security"]
    ws = pathlib.Path(seen[0][1]["env"]["SDLC_WORKSPACE"])
    first = seen[0][0]
    assert first[3] == str(ws / "inputs" / "ticket.md") and first[-2:] == ["--repo", str(ws / "repo")] and seen[1][0][-2:] == ["--repo", str(ws / "repo")]
    assert (ws / "inputs" / "ticket.md").read_text() == "AC1"
    assert "x = 2" in (ws / "repo" / "a.py").read_text() and REAL_RUN(["git", "-C", str(ws / "repo"), "diff", "--stat"], capture_output=True, text=True).stdout.strip()
    assert r["outcome"] == "completed"


def test_every_agent_has_at_least_two_cases_and_each_case_names_its_documents():
    root = pathlib.Path(__file__).resolve().parents[1]
    cases = json.loads((root / "evals" / "cases.json").read_text())
    by = {}
    for c in cases:
        by[c["agent"]] = by.get(c["agent"], 0) + 1
        assert c.get("docs") or c.get("inputs") or c.get("before") or c.get("files"), c["id"]
    assert set(by) == {"triage", "architect", "coder", "qa", "review", "release", "sre"} and min(by.values()) >= 2


def test_a_case_can_expect_planted_problems_and_the_row_carries_the_variant_and_subagent_counts(monkeypatch):
    seen = []
    fake_agent(monkeypatch, GOOD + [dict(event="subagent_end"), dict(event="tool_call")], seen)
    orig = E.run_case

    def writes_output(cmd, **kw):
        ws = pathlib.Path(kw["env"]["SDLC_WORKSPACE"])
        (ws / "review" / "briefs").mkdir(parents=True, exist_ok=True)
        (ws / "review" / "briefs" / "out.md").write_text("The ADMIN_TOKEN is hard coded.")
        (ws / "runs.jsonl").write_text("".join(json.dumps(dict(run="r", **e)) + "\n" for e in GOOD + [dict(event="subagent_end"), dict(event="tool_call")]))
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
    monkeypatch.setattr(E.subprocess, "run", writes_output)
    r = orig(dict(id="c5", agent="review", step="security", output="out.md", expect=["ADMIN_TOKEN", "(?i)sql inject"]), variant="subagents", extra_env={"SDLC_REVIEW_SUBAGENTS": "1"})
    assert (r["variant"], r["found"], r["expected"], r["subagents"], r["tool_calls"]) == ("subagents", 1, 2, 1, 1)


def test_compare_separates_variants_and_shows_planted_problems_found(tmp_path):
    f = tmp_path / "r.jsonl"
    row = lambda v, found: json.dumps(dict(agent="review", prompt_version="p", model="haiku", variant=v, repair_needed=False, final_met=True, calls=1, usd=0.01, found=found, expected=2))
    f.write_text("\n".join([row("", 1), row("subagents", 2)]) + "\n")
    out = E.compare(f)
    assert "subagents" in out and "1/2" in out and "2/2" in out


def test_the_hard_review_cases_plant_many_problems_and_every_expectation_is_a_valid_pattern():
    import re
    root = pathlib.Path(__file__).resolve().parents[1]
    cases = {c["id"]: c for c in json.loads((root / "evals" / "cases.json").read_text())}
    for cid, n in (("review-security-hard", 8), ("review-interfaces-hard", 10)):
        c = cases[cid]
        assert len(c["expect"]) == n and c["output"] and c["repo"]["changes"] and c["repo"]["files"].keys() == c["repo"]["changes"].keys()
        [re.compile(p) for p in c["expect"]]
        assert not any(re.search(p, "## Status\nDraft\n") for p in c["expect"])  # an empty draft finds nothing
        for rel in c["repo"]["changes"]:
            compile(c["repo"]["changes"][rel], rel, "exec")  # both versions are valid Python
            compile(c["repo"]["files"][rel], rel, "exec")


# ---- the gate: several runs per case, compared with a saved baseline ------------------------------------------------------------------------------------

def row(case, agent, met=True, repair=False, usd=0.01, calls=1, found=None, expected=None, pv="p1", model="haiku"):
    return dict(case=case, agent=agent, final_met=met, repair_needed=repair, usd=usd, calls=calls, found=found, expected=expected, prompt_version=pv, model=model)


def test_summarize_gives_rates_per_agent_and_per_case():
    s = E.summarize([row("a1", "qa"), row("a1", "qa", met=False, repair=True), row("b1", "review", found=2, expected=4), row("b1", "review", found=4, expected=4)])
    assert s["agents"]["qa"]["runs"] == 2 and s["agents"]["qa"]["final_met"] == 0.5 and s["agents"]["qa"]["first_draft"] == 0.5 and s["agents"]["qa"]["found"] is None
    assert s["agents"]["review"]["found"] == 0.75 and s["cases"]["b1"]["runs"] == 2 and s["agents"]["qa"]["prompts"] == ["p1"]


def test_judge_fails_on_a_clear_fall_in_met_or_found_and_only_warns_on_the_rest():
    base = E.summarize([row("c", "qa") for _ in range(6)] + [row("d", "review", found=4, expected=4) for _ in range(6)])
    one_bad = E.summarize([row("c", "qa", met=False)] + [row("c", "qa") for _ in range(5)] + [row("d", "review", found=4, expected=4) for _ in range(6)])
    assert E.judge(one_bad, base)[0] == []  # one bad run in six is within the tolerance
    two_bad = E.summarize([row("c", "qa", met=False) for _ in range(2)] + [row("c", "qa") for _ in range(4)] + [row("d", "review", found=2, expected=4) for _ in range(6)])
    fails, warns, notes = E.judge(two_bad, base)
    assert any("qa: checks met at the end fell from 100% to 67%" in f for f in fails) and any("review: planted problems found fell from 100% to 50%" in f for f in fails)
    soft = E.summarize([row("c", "qa", repair=True, usd=0.05) for _ in range(6)] + [row("d", "review", found=4, expected=4) for _ in range(6)])
    fails, warns, notes = E.judge(soft, base)
    assert fails == [] and any("first drafts passing fell" in w for w in warns) and any("cost per run rose" in w for w in warns)


def test_judge_notes_a_changed_prompt_or_model_and_agents_missing_or_new():
    base = E.summarize([row("c", "qa"), row("d", "sre")])
    new = E.summarize([row("c", "qa", pv="p2", model="sonnet"), row("e", "coder")])
    fails, warns, notes = E.judge(new, base)
    text = " | ".join(notes + warns)
    assert "qa: the prompt version changed" in text and "qa: the model changed" in text and "sre: in the baseline but not run" in text and "coder: not in the baseline yet" in text


def gate_env(monkeypatch, tmp_path, rows):
    it = iter(rows)
    monkeypatch.setattr(E, "run_case", lambda c, model=None, variant="", env=None: dict(next(it)))
    lines = []
    return dict(baseline=tmp_path / "baseline.json", results=tmp_path / "results.jsonl", out=lines.append), lines


def test_gate_without_a_baseline_reports_and_can_save_one(monkeypatch, tmp_path):
    kw, lines = gate_env(monkeypatch, tmp_path, [row("c", "qa")] * 6)
    assert E.gate([dict(id="c"), dict(id="d")], repeat=3, save=True, **kw) == 0
    text = "\n".join(lines)
    assert "no baseline yet" in text.lower() and "Saved baseline.json" in text and "6 runs" in text
    saved = json.loads((tmp_path / "baseline.json").read_text())
    assert saved["repeat"] == 3 and saved["summary"]["agents"]["qa"]["runs"] == 6 and len((tmp_path / "results.jsonl").read_text().splitlines()) == 6
    assert json.loads((tmp_path / "results.jsonl").read_text().splitlines()[0])["batch"]


def test_gate_exits_1_on_a_regression_and_refuses_to_replace_the_baseline_unless_forced(monkeypatch, tmp_path):
    kw, lines = gate_env(monkeypatch, tmp_path, [row("c", "qa")] * 6)
    E.gate([dict(id="c")] * 2, repeat=3, save=True, **kw)
    before = (tmp_path / "baseline.json").read_text()
    kw, lines = gate_env(monkeypatch, tmp_path, [row("c", "qa", met=False)] * 3 + [row("c", "qa")] * 3)
    assert E.gate([dict(id="c")] * 2, repeat=3, save=True, **kw) == 1
    assert any("REGRESSION: qa" in x for x in lines) and any("Not saving the baseline" in x for x in lines) and (tmp_path / "baseline.json").read_text() == before
    kw, lines = gate_env(monkeypatch, tmp_path, [row("c", "qa", met=False)] * 3 + [row("c", "qa")] * 3)
    assert E.gate([dict(id="c")] * 2, repeat=3, save=True, force=True, **kw) == 1 and (tmp_path / "baseline.json").read_text() != before


def test_gate_stops_at_the_cost_limit_and_says_the_comparison_is_partial(monkeypatch, tmp_path):
    kw, lines = gate_env(monkeypatch, tmp_path, [row("c", "qa", usd=0.6)] * 10)
    assert E.gate([dict(id="c")] * 2, repeat=3, max_usd=1.0, save=True, **kw) == 2
    text = "\n".join(lines)
    assert "STOPPED" in text and "partial" in text and "Not saving the baseline" in text and not (tmp_path / "baseline.json").exists()
    assert len((tmp_path / "results.jsonl").read_text().splitlines()) == 2


def test_gate_passes_when_nothing_changed(monkeypatch, tmp_path):
    kw, lines = gate_env(monkeypatch, tmp_path, [row("c", "qa")] * 6)
    E.gate([dict(id="c")] * 2, repeat=3, save=True, **kw)
    kw, lines = gate_env(monkeypatch, tmp_path, [row("c", "qa")] * 6)
    assert E.gate([dict(id="c")] * 2, repeat=3, **kw) == 0 and any("no change beyond the tolerances" in x for x in lines)


def test_the_command_line_shows_the_baseline_and_selects_cases(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(E, "BASELINE", tmp_path / "none.json")
    E.main(["baseline"])
    assert "No baseline saved yet" in capsys.readouterr().out
    seen = []
    monkeypatch.setattr(E, "gate", lambda cases, *a, **k: (seen.append([c["id"] for c in cases]), 0)[1])
    try:
        E.main(["gate", "--case", "qa-scope", "--case", "qa-usecases"])
    except SystemExit as e:
        assert e.code == 0
    assert seen == [["qa-usecases", "qa-scope"]]
