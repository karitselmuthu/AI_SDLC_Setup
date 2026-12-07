"""The evaluation harness (evals/run.py): cases are run through the real command-line agent, scored from the run record, and compared per prompt version and model."""
import importlib.util
import json
import pathlib
import subprocess

SPEC = importlib.util.spec_from_file_location("evals_run", pathlib.Path(__file__).resolve().parents[1] / "evals" / "run.py")
E = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(E)


def fake_agent(monkeypatch, events, seen):
    def run(cmd, **kw):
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
    assert cmd[1].endswith("architect/agent.py") and cmd[2] == "design" and cmd[3] == str(ws / "inputs" / "rfp.md") and (ws / "architect" / "briefs" / "requirements.md").read_text() == "R-001"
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
        assert (root / c["agent"] / "agent.py").exists() and c["step"]
        assert all((root / src).exists() for src in c.get("inputs", {}).values())
