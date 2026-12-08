"""Structured subagent results (subagents.py): evidence is verified, a bad reply gets one repair, the parent reconciles in code."""
import json
import subprocess
import sys

from sdlc import core
from sdlc import subagents as S


def reply(d):
    return json.dumps(dict(type="result", result=d if isinstance(d, str) else json.dumps(d), total_cost_usd=0.01, num_turns=1, usage={}))


GOOD = dict(findings=[dict(severity="high", claim="The key is hard coded", evidence=dict(file="app.py", line=3, quote="API_KEY = 'abc'"))], confidence="high", not_checked=["tests"])


def setup(monkeypatch, tmp_path, replies):
    monkeypatch.setenv("SDLC_WORKSPACE", str(tmp_path))
    monkeypatch.setenv("SDLC_RUNS_LOG", str(tmp_path / "runs.jsonl"))
    monkeypatch.setattr(core, "sessions", {})
    (tmp_path / "app.py").write_text("import os\n\nAPI_KEY = 'abc'\n")
    it, seen = iter(replies), []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: (seen.append(cmd), type("R", (), dict(stdout=next(it)))())[1])
    monkeypatch.setattr(sys, "argv", ["/x/review/agent.py", "security"])
    return seen


def test_a_finding_with_real_evidence_is_kept_and_the_event_is_recorded(monkeypatch, tmp_path):
    setup(monkeypatch, tmp_path, [reply("```json\n" + json.dumps(GOOD) + "\n```")])
    with core.traced("review", "security"):
        r = S.delegate_findings("sec", "check", "role", [tmp_path])
    assert r["findings"] == [dict(severity="high", claim="The key is hard coded", file="app.py", line=3, quote="API_KEY = 'abc'")] and r["dropped"] == [] and r["not_checked"] == ["tests"]
    ev = [json.loads(x) for x in (tmp_path / "runs.jsonl").read_text().splitlines()]
    assert [e for e in ev if e["event"] == "subagent_result"][0]["findings"] == 1


def test_findings_without_valid_evidence_are_dropped_and_counted_never_passed_on(monkeypatch, tmp_path):
    bad = dict(findings=[dict(severity="high", claim="x", evidence=dict(file="app.py", quote="not in the file")), dict(severity="high", claim="y", evidence=dict(file="nope.py", quote="q")),
                         dict(severity="low", claim="z"), dict(severity="bogus", claim="w", evidence=dict(file="app.py", quote="import os")),
                         dict(severity="low", claim="outside", evidence=dict(file="../escape.txt", quote="q"))] + GOOD["findings"], confidence="medium")
    setup(monkeypatch, tmp_path, [reply(bad)])
    with core.traced("review", "security"):
        r = S.delegate_findings("sec", "check", "role", [tmp_path])
    assert [f["claim"] for f in r["findings"]] == ["The key is hard coded"] and len(r["dropped"]) == 5
    assert "the quote is not in the file" in r["dropped"] and "the file was not found in the allowed folders" in r["dropped"]


def test_a_reply_that_is_not_json_is_repaired_once_in_a_fresh_conversation_then_given_up(monkeypatch, tmp_path):
    seen = setup(monkeypatch, tmp_path, [reply("I think there is a problem."), reply(GOOD)])
    with core.traced("review", "security"):
        r = S.delegate_findings("sec", "check", "role", [tmp_path])
    assert len(r["findings"]) == 1 and len(seen) == 2 and "could not be used" in seen[1][2] and "no JSON object" in seen[1][2]
    setup(monkeypatch, tmp_path, [reply("nothing"), reply("still nothing")])
    with core.traced("review", "security"):
        r = S.delegate_findings("sec", "check", "role", [tmp_path])
    assert "not usable twice" in r["error"]


def test_a_refused_or_failed_subagent_is_an_error_result_not_a_crash(monkeypatch, tmp_path):
    setup(monkeypatch, tmp_path, [])
    monkeypatch.setenv("SDLC_MAX_SUBAGENTS", "0")
    monkeypatch.setattr(core, "MAX_SUBAGENTS", 0)
    with core.traced("review", "security"):
        r = S.delegate_findings("sec", "check", "role", [tmp_path])
    assert "was not started" in r["error"]


def test_reconcile_joins_duplicates_lists_conflicts_and_failures():
    f = lambda sev, claim="Key is hard coded", line=3: dict(severity=sev, claim=claim, file="app.py", line=line, quote="API_KEY")
    a = dict(name="sec", findings=[f("high")], dropped=["x"], confidence="high", not_checked=["tests"])
    b = dict(name="api", findings=[f("high"), f("low", "Other thing", 9)], dropped=[], confidence="low", not_checked=["tests", "docs"])
    c = dict(name="std", findings=[f("low")], dropped=[], confidence="medium", not_checked=[])
    d = dict(name="slow", error="Error: timed out")
    rec = S.reconcile([a, b, c, d])
    assert len(rec["findings"]) == 3
    joined = [x for x in rec["findings"] if x["claim"] == "Key is hard coded" and x["severity"] == "high"][0]
    assert joined["by"] == ["sec", "api"]
    assert rec["conflicts"] and "app.py:3" in rec["conflicts"][0] and "std say low" in rec["conflicts"][0]
    assert rec["failed"] == ["slow: Error: timed out"] and rec["dropped"] == 1 and rec["not_checked"] == ["docs", "tests"]


def test_render_names_who_raised_each_finding_and_flags_disagreement_and_gaps():
    rec = S.reconcile([dict(name="sec", findings=[dict(severity="high", claim="c1", file="a.py", line=1, quote="q1")], dropped=[], confidence="high", not_checked=["perf"]),
                       dict(name="api", error="Error: x")])
    text = S.render(rec)
    assert "| high | c1 | `a.py:1` \"q1\" | sec |" in text and "did not deliver" in text and "**Not checked:** perf" in text
    assert "No findings with verified evidence" in S.render(S.reconcile([]))


def test_the_review_pilot_gives_the_parent_the_reconciled_table_and_one_analyst_per_concern(monkeypatch, tmp_path):
    from agents.review import agent as R
    calls = []
    monkeypatch.setattr(S, "delegate_findings", lambda name, prompt, role, roots: (calls.append((name, prompt, roots)),
                        dict(name=name, findings=[dict(severity="high", claim="Hard coded token", file="app.py", line=3, quote="ADMIN_TOKEN")], dropped=[], confidence="high", not_checked=[]))[1])
    text = R.pilot_analysis("security", tmp_path / "briefs", tmp_path / "repo")
    assert [c[0] for c in calls] == ["security-input-and-injection", "security-secrets-and-access", "security-data-and-logging"]
    assert all(str(tmp_path / "briefs" / "change.diff") in c[1] and c[2] == [tmp_path / "repo", tmp_path / "briefs"] for c in calls)
    assert "advisory" in text and "Hard coded token" in text and "security-input-and-injection, security-secrets-and-access, security-data-and-logging" in text
    assert [k for k in R.PILOT] == ["security", "interfaces"]


def test_the_pilot_is_off_unless_the_switch_is_set():
    import inspect
    from agents.review import agent as R
    assert 'os.environ.get("SDLC_REVIEW_SUBAGENTS") == "1"' in inspect.getsource(R.run_step)
