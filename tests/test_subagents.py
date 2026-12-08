"""core.delegate: bounded subagents (read-only, depth 1, count and cost caps, parent's budget, cheaper model, run-record events)."""
import json
import subprocess
import sys

from sdlc import core

REPLY = json.dumps(dict(type="result", result="finding", total_cost_usd=0.3, num_turns=1, usage={}))


def setup(monkeypatch, tmp_path, reply=REPLY):
    monkeypatch.setenv("SDLC_WORKSPACE", str(tmp_path))
    monkeypatch.setenv("SDLC_RUNS_LOG", str(tmp_path / "runs.jsonl"))
    monkeypatch.setattr(core, "sessions", {})
    seen = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: (seen.append(cmd), type("R", (), dict(stdout=reply))())[1])
    monkeypatch.setattr(sys, "argv", ["/x/review/agent.py", "security"])
    return seen


def events(tmp_path):
    return [json.loads(x) for x in (tmp_path / "runs.jsonl").read_text().splitlines()]


def test_a_subagent_runs_read_only_on_the_cheap_model_with_its_own_call_cap_and_is_recorded(monkeypatch, tmp_path):
    seen = setup(monkeypatch, tmp_path)
    with core.traced("review", "security"):
        assert core.delegate("security-analyst", "look", "You check security.") == "finding"
    cmd = seen[0]
    assert cmd[cmd.index("--tools") + 1] == "Read,Grep,Glob" and cmd[cmd.index("--model") + 1] == "haiku" and cmd[cmd.index("--max-budget-usd") + 1] == "0.5"
    ev = events(tmp_path)
    start, end = [e for e in ev if e["event"] == "subagent_start"][0], [e for e in ev if e["event"] == "subagent_end"][0]
    assert start["name"] == "security-analyst" and end["usd"] == 0.3 and end["calls"] == 1 and end["ok"] is True
    assert not [k for k in core.AGENTS if k.startswith("sub:")]  # nothing is left registered


def test_the_model_can_be_chosen_by_environment(monkeypatch, tmp_path):
    seen = setup(monkeypatch, tmp_path)
    monkeypatch.setenv("SDLC_MODEL_SUBAGENT", "sonnet")
    with core.traced("review", "security"):
        core.delegate("a", "p", "r")
    assert seen[0][seen[0].index("--model") + 1] == "sonnet"


def test_a_subagent_cannot_start_another_and_depth_resets_afterwards(monkeypatch, tmp_path):
    setup(monkeypatch, tmp_path)
    with core.traced("review", "security"):
        core.SUB["depth"] = 1  # as if inside a subagent
        assert "cannot start another" in core.delegate("inner", "p", "r")
        core.SUB["depth"] = 0
        assert core.delegate("outer", "p", "r") == "finding" and core.SUB["depth"] == 0


def test_subagents_may_not_have_edit_write_or_bash_tools(monkeypatch, tmp_path):
    seen = setup(monkeypatch, tmp_path)
    with core.traced("review", "security"):
        for tools in ("Read,Edit", "Bash", "Write,Read"):
            assert "may only use" in core.delegate("x", "p", "r", tools=tools)
    assert not seen


def test_the_count_cap_stops_the_next_subagent_and_it_is_recorded_and_audited(monkeypatch, tmp_path):
    seen = setup(monkeypatch, tmp_path)
    monkeypatch.setenv("SDLC_MAX_SUBAGENTS", "2")
    with core.traced("review", "security"):
        assert [core.delegate(f"a{i}", "p", "r") for i in range(2)] == ["finding"] * 2
        out = core.delegate("a3", "p", "r")
    assert out.startswith("Error:") and "SDLC_MAX_SUBAGENTS" in out and len(seen) == 2
    assert [e for e in events(tmp_path) if e["event"] == "subagent_refused"][0]["name"] == "a3"
    assert "subagent_refused" in core.audit.path().read_text()


def test_the_subagent_budget_stops_the_next_one_after_the_money_is_spent(monkeypatch, tmp_path):
    seen = setup(monkeypatch, tmp_path)
    monkeypatch.setenv("SDLC_SUBAGENT_BUDGET_USD", "0.5")  # each reply costs 0.30
    with core.traced("review", "security"):
        assert core.delegate("a", "p", "r") == "finding" and core.delegate("b", "p", "r") == "finding"  # 0.30 < 0.5, so the second still starts
        out = core.delegate("c", "p", "r")  # 0.60 spent
    assert "SDLC_SUBAGENT_BUDGET_USD" in out and len(seen) == 2


def test_subagent_spend_counts_toward_the_parents_run_budget_and_call_cap(monkeypatch, tmp_path):
    seen = setup(monkeypatch, tmp_path)
    monkeypatch.setenv("SDLC_RUN_BUDGET_USD_REVIEW", "0.5")
    with core.traced("review", "security"):
        assert core.delegate("a", "p", "r") == "finding" and core.delegate("b", "p", "r") == "finding"  # 0.6 spent, over 0.5
        out = core.delegate("c", "p", "r")
    assert "SDLC_RUN_BUDGET_USD" in out and len(seen) == 2
    assert core.run_budget("sub:review:x-1") == 0.5


def test_each_new_step_run_starts_with_no_subagents(monkeypatch, tmp_path):
    setup(monkeypatch, tmp_path)
    monkeypatch.setenv("SDLC_MAX_SUBAGENTS", "1")
    for _ in range(2):
        with core.traced("review", "security"):
            assert core.delegate("a", "p", "r") == "finding"


def test_outside_a_step_run_and_with_a_bad_name_nothing_is_started(monkeypatch, tmp_path):
    seen = setup(monkeypatch, tmp_path)
    assert "only inside a step run" in core.delegate("a", "p", "r")
    with core.traced("review", "security"):
        assert "must be lower case" in core.delegate("Bad Name!", "p", "r")
    assert not seen


def test_a_failed_subagent_call_is_reported_as_not_ok(monkeypatch, tmp_path):
    setup(monkeypatch, tmp_path, reply="Error: usage limit reached")
    monkeypatch.setenv("SDLC_CALL_RETRIES", "0")
    monkeypatch.setattr(core, "CALL_RETRIES", 0)
    with core.traced("review", "security"):
        assert core.delegate("a", "p", "r").startswith("Error:")
    assert [e for e in events(tmp_path) if e["event"] == "subagent_end"][0]["ok"] is False
