"""Metrics and alerts (web/metrics.py) computed from run records, and the page endpoint that limits them to the caller's projects."""
import json
import time

import pytest

from test_users import U, PW, cookie, team  # noqa: F401
from test_users import web  # noqa: F401
from web import app, metrics as M

NOW = time.mktime(time.strptime("2026-12-08T12:00:00", "%Y-%m-%dT%H:%M:%S"))


def run(i, agent="review", step="security", t="2026-12-08T09:00:00", outcome="completed", secs=60, usd=0.1, calls=2, repairs=0, met=True, extra=()):
    rid = f"r{i}"
    ev = [dict(event="start", t=t), *[dict(event="model_call", usd=usd / calls) for _ in range(calls)], *[dict(event="repair") for _ in range(repairs)],
          *([dict(event="check_failed")] if repairs else []), dict(event="completion", met=met), dict(event="end", outcome=outcome, secs=secs), *extra]
    return [dict(run=rid, agent=agent, step=step, **e) for e in ev]


def load(tmp_path, *runs, project="p"):
    f = tmp_path / "runs.jsonl"
    f.write_text("\n".join(json.dumps(e) for r in runs for e in r))
    return M.read_runs(f, project)


def test_read_runs_summarises_each_run_and_skips_garbage(tmp_path):
    (tmp_path / "runs.jsonl").write_text("not json\n" + "\n".join(json.dumps(e) for e in run(1, repairs=1, usd=0.2)) + '\n{"event": "start"}\n')
    rs = M.read_runs(tmp_path / "runs.jsonl", "p")
    assert len(rs) == 1 and rs[0]["calls"] == 2 and round(rs[0]["usd"], 2) == 0.2 and rs[0]["repairs"] == 1 and rs[0]["met"] is True and rs[0]["secs"] == 60
    assert M.read_runs(tmp_path / "missing.jsonl", "p") == []


def test_percentiles_are_nearest_rank():
    assert M.pct([], 50) is None and M.pct([5], 95) == 5 and M.pct(list(range(1, 11)), 50) == 5 and M.pct(list(range(1, 101)), 95) == 95


def test_metrics_group_by_agent_and_step_and_count_first_drafts_errors_and_cost(tmp_path):
    rs = load(tmp_path, run(1), run(2, repairs=1, met=False), run(3, outcome="error: ValueError: x", secs=10), run(4, step="correctness", usd=0.3))
    m = M.compute(rs, 7, NOW)
    sec = next(r for r in m["steps"] if r["step"] == "security")
    assert (sec["runs"], sec["errors"], sec["unmet"], sec["judged"], sec["first_draft"], sec["repairs"]) == (3, 1, 1, 3, 2, 1) and sec["p50"] == 60 and sec["p95"] == 60
    assert m["total"]["runs"] == 4 and m["trend"] == [dict(day="2026-12-08", runs=4, errors=1, usd=m["trend"][0]["usd"])]


def test_the_window_leaves_out_older_runs(tmp_path):
    rs = load(tmp_path, run(1, t="2026-11-01T09:00:00"), run(2))
    assert M.compute(rs, 7, NOW)["total"]["runs"] == 1 and M.compute(rs, 90, NOW)["total"]["runs"] == 2


def test_failure_rate_alert_needs_enough_runs_and_a_rate_over_the_limit(tmp_path):
    bad = lambda i: run(i, outcome="error: X: y")
    few = M.compute(load(tmp_path, *[bad(i) for i in range(4)]), 7, NOW)
    assert not [a for a in few["alerts"] if "ended in an error" in a["text"]]
    many = M.compute(load(tmp_path, *[bad(i) for i in range(3)], *[run(i + 10) for i in range(3)]), 7, NOW)
    a = [a for a in many["alerts"] if "ended in an error" in a["text"]]
    assert a and a[0]["level"] == "alert" and "3 of 6" in a[0]["text"]
    assert not [a for a in M.compute(load(tmp_path, bad(1), *[run(i + 10) for i in range(9)]), 7, NOW)["alerts"] if "ended in an error" in a["text"]]


def test_unmet_checks_and_slow_runs_raise_watch_alerts(tmp_path):
    rs = load(tmp_path, *[run(i, met=i < 2, secs=900) for i in range(6)])
    texts = [a["text"] for a in M.compute(rs, 7, NOW)["alerts"]]
    assert any("unmet checks" in t for t in texts) and any("95th percentile" in t for t in texts)


def test_cap_stops_expensive_runs_retries_denials_and_refused_subagents_each_alert(tmp_path):
    rs = load(tmp_path, run(1, usd=5, extra=[dict(event="run_budget_stop")]), run(2, extra=[dict(event="model_call_failed")] * 2 + [dict(event="model_call_retry")]),
              run(3, extra=[dict(event="tool_denied")]), run(4, extra=[dict(event="subagent_refused")]))
    texts = " | ".join(a["text"] for a in M.compute(rs, 7, NOW)["alerts"])
    for needle in ("stopped by its cost or call cap", "one run cost $5.00", "2 model calls failed and 1 were retried", "tool call(s) refused", "subagent(s) refused"):
        assert needle in texts, needle


def test_daily_spend_alert_and_alerts_sort_with_the_serious_first(tmp_path):
    rs = load(tmp_path, run(1, usd=12), run(2, usd=12, t="2026-12-08T10:00:00"), run(3, extra=[dict(event="tool_denied")]))
    alerts = M.compute(rs, 7, NOW)["alerts"]
    assert alerts[0]["level"] == "alert" and "spent today" in alerts[0]["text"] and alerts[-1]["level"] == "watch"


def test_thresholds_come_from_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("SDLC_ALERT_RUN_USD", "0.05")
    monkeypatch.setenv("SDLC_ALERT_P95_SECS", "junk")
    assert M.thresholds()["run_usd"] == 0.05 and M.thresholds()["p95_secs"] == 600
    assert any("one run cost" in a["text"] for a in M.compute(load(tmp_path, run(1, usd=0.1)), 7, NOW)["alerts"])


def test_the_endpoint_shows_only_the_projects_the_caller_may_see(web, team):
    root = cookie("root")
    a = web("POST", "/api/projects", dict(name="Metrics alpha", description="Visible to the member."), headers=root)[1]["id"]
    b = web("POST", "/api/projects", dict(name="Metrics beta", description="Hidden from the member."), headers=root)[1]["id"]
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    for pid, n in ((a, 1), (b, 3)):
        (app.PROJECTS / pid / "runs.jsonl").write_text("\n".join(json.dumps(e) for i in range(n) for e in run(f"{pid}{i}", t=now)))
    U.add("mem", PW, viewer=True, projects=[a])
    assert web("GET", "/api/metrics", headers=root)[1]["total"]["runs"] == 4
    assert web("GET", "/api/metrics", headers=cookie("mem"))[1]["total"]["runs"] == 1
    assert web("GET", "/api/metrics?days=0", headers=root)[0] == 200 and web("GET", "/api/metrics?days=x", headers=root)[0] == 400
