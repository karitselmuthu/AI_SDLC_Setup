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
    assert kw["env"]["SDLC_BLOCK_UNMET"] == "0" and kw["env"]["SDLC_SEPARATION"] == "0"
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
