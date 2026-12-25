"""Metrics and alerts computed from the run records (runs.jsonl) of the projects a person may see. Read-only: nothing here changes a run.

Per agent and step: runs, how many ended in an error or a stop, how many had unmet checks at the end, first-draft pass rate, repairs, model calls, cost, and how long they took
(median and 95th percentile). A trend per day. Alerts are rules over the same window, with thresholds from the environment (defaults below):

    SDLC_ALERT_FAIL_RATE (0.2)  runs that ended in an error, over the window, once there are at least SDLC_ALERT_MIN_RUNS (5) of them
    SDLC_ALERT_UNMET_RATE (0.3) runs whose checks were not met at the end
    SDLC_ALERT_P95_SECS (600)   a step's 95th percentile run time
    SDLC_ALERT_RUN_USD (3)      one run's cost            SDLC_ALERT_DAY_USD (20)  spend in one day
    SDLC_ALERT_WAIT_SECS (86400) a gate's 95th percentile wait for a person, once it has SDLC_ALERT_MIN_RUNS answers
    any run stopped by its cost or call cap, any model call retried or failed 3 times or more, any tool call the CLI refused, any subagent refused

Human wait per gate: the time from an approval prompt (approval_requested) to a person's answer (approval_asked), per agent, step and role. Automatic approvals
(SDLC_AUTO_APPROVE, the approval policy) are counted, not timed. A prompt answered after the run record was cut short is not counted.
"""
import json
import os
import time
from collections import defaultdict


def num(name, default):
    try:
        return float(os.environ.get(name) or default)
    except ValueError:
        return float(default)


def thresholds():
    return dict(fail_rate=num("SDLC_ALERT_FAIL_RATE", 0.2), unmet_rate=num("SDLC_ALERT_UNMET_RATE", 0.3), min_runs=int(num("SDLC_ALERT_MIN_RUNS", 5)), p95_secs=num("SDLC_ALERT_P95_SECS", 600),
                run_usd=num("SDLC_ALERT_RUN_USD", 3), day_usd=num("SDLC_ALERT_DAY_USD", 20), failed_calls=3, wait_secs=num("SDLC_ALERT_WAIT_SECS", 86400))


def epoch(t):
    try:
        return time.mktime(time.strptime(t, "%Y-%m-%dT%H:%M:%S"))
    except (TypeError, ValueError):
        return None


def gate_name(role):
    """The role a prompt asked for, without the separation-of-duties note; a blocked prompt (checks not met) is its own gate."""
    return "send back (checks not met)" if role.startswith("BLOCKED") else role.split(" (SEPARATION OF DUTIES")[0]


def pct(values, q):
    """Nearest-rank percentile; None for no values."""
    v = sorted(values)
    return v[max(0, -(-len(v) * q // 100) - 1)] if v else None


def read_runs(path, project):
    """One summary per run id in a runs.jsonl."""
    runs = {}
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return []
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if not isinstance(r, dict) or not r.get("run"):
            continue
        s = runs.setdefault(r["run"], dict(project=project, run=r["run"], agent=r.get("agent", ""), step=r.get("step", ""), t="", outcome="", secs=None, usd=0.0, calls=0, repairs=0, check_failed=0,
                                           met=None, failed_calls=0, retries=0, cap_stops=0, denied=0, sub_refused=0, waits=[], auto=0, asked={}))
        e = r.get("event")
        if e == "start":
            s["t"] = r.get("t", "")
        elif e == "end":
            s["outcome"], s["secs"] = str(r.get("outcome", "")), r.get("secs")
        elif e == "model_call":
            s["calls"] += 1
            s["usd"] += float(r.get("usd") or 0)
        elif e == "model_call_failed":
            s["failed_calls"] += 1
        elif e == "model_call_retry":
            s["retries"] += 1
        elif e == "repair":
            s["repairs"] += 1
        elif e == "check_failed":
            s["check_failed"] += 1
        elif e == "completion":
            s["met"] = bool(r.get("met"))
        elif e in ("run_budget_stop", "run_calls_stop"):
            s["cap_stops"] += 1
        elif e == "tool_denied":
            s["denied"] += 1
        elif e == "subagent_refused":
            s["sub_refused"] += 1
        elif e == "approval_requested":
            s["asked"][r.get("role", "")] = epoch(r.get("t"))
        elif e == "approval_asked":
            t0 = s["asked"].pop(r.get("role", ""), None)
            if r.get("source") == "auto":
                s["auto"] += 1
            elif t0 is not None and (t1 := epoch(r.get("t"))) is not None:
                s["waits"].append((gate_name(r.get("role", "")), max(0.0, t1 - t0)))
    return [s for s in runs.values() if s["t"]]


def compute(runs, days=7, now=None):
    """Metrics and alerts over the runs that started in the last `days` days (by the run's own recorded time)."""
    now = now or time.time()
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now - days * 86400))
    today = time.strftime("%Y-%m-%d", time.localtime(now))
    rs = [r for r in runs if r["t"] >= since]
    th = thresholds()
    errored = lambda r: r["outcome"].startswith("error")
    groups = defaultdict(list)
    for r in rs:
        groups[(r["agent"], r["step"])].append(r)
    rows = []
    for (agent, step), g in sorted(groups.items()):
        secs = [r["secs"] for r in g if isinstance(r["secs"], (int, float))]
        judged = [r for r in g if r["met"] is not None]
        rows.append(dict(agent=agent, step=step, runs=len(g), errors=sum(errored(r) for r in g), stopped=sum(r["outcome"].startswith("stopped") for r in g),
                         unmet=sum(r["met"] is False for r in judged), judged=len(judged), first_draft=sum(r["check_failed"] == 0 and r["repairs"] == 0 for r in g), repairs=sum(r["repairs"] for r in g),
                         calls=sum(r["calls"] for r in g), usd=round(sum(r["usd"] for r in g), 4), p50=pct(secs, 50), p95=pct(secs, 95)))
    waits = defaultdict(list)
    for r in rs:
        for role, secs in r["waits"]:
            waits[(r["agent"], r["step"], role)].append(secs)
    gates = [dict(agent=a, step=st, gate=g, answers=len(v), p50=pct(v, 50), p95=pct(v, 95), longest=max(v), total=sum(v)) for (a, st, g), v in sorted(waits.items())]
    days_map = defaultdict(lambda: dict(runs=0, errors=0, usd=0.0))
    for r in rs:
        d = days_map[r["t"][:10]]
        d["runs"] += 1
        d["errors"] += errored(r)
        d["usd"] = round(d["usd"] + r["usd"], 4)
    alerts = []
    add = lambda level, scope, text: alerts.append(dict(level=level, scope=scope, text=text))
    for row in rows:
        scope = f"{row['agent']}:{row['step']}"
        if row["runs"] >= th["min_runs"] and row["errors"] / row["runs"] > th["fail_rate"]:
            add("alert", scope, f"{row['errors']} of {row['runs']} runs ended in an error (limit {th['fail_rate']:.0%})")
        if row["judged"] >= th["min_runs"] and row["unmet"] / row["judged"] > th["unmet_rate"]:
            add("watch", scope, f"{row['unmet']} of {row['judged']} runs finished with unmet checks (limit {th['unmet_rate']:.0%})")
        if row["runs"] >= th["min_runs"] and row["p95"] is not None and row["p95"] > th["p95_secs"]:
            add("watch", scope, f"95th percentile run time {row['p95']:.0f} s is over {th['p95_secs']:.0f} s")
    for g in gates:
        if g["answers"] >= th["min_runs"] and g["p95"] > th["wait_secs"]:
            add("watch", f"{g['agent']}:{g['step']} · {g['gate']}", f"95th percentile wait for a person {g['p95'] / 3600:.1f} h is over {th['wait_secs'] / 3600:g} h")
    for r in rs:
        scope = f"{r['project']} · {r['agent']}:{r['step']}"
        if r["cap_stops"]:
            add("alert", scope, "stopped by its cost or call cap")
        if r["usd"] > th["run_usd"]:
            add("watch", scope, f"one run cost ${r['usd']:.2f} (limit ${th['run_usd']:g})")
        if r["failed_calls"] + r["retries"] >= th["failed_calls"]:
            add("watch", scope, f"{r['failed_calls']} model calls failed and {r['retries']} were retried in one run")
        if r["denied"]:
            add("watch", scope, f"{r['denied']} tool call(s) refused by the CLI's rules")
        if r["sub_refused"]:
            add("watch", scope, f"{r['sub_refused']} subagent(s) refused")
    spent_today = round(sum(r["usd"] for r in runs if r["t"][:10] == today), 4)
    if spent_today > th["day_usd"]:
        add("alert", "all projects", f"${spent_today:.2f} spent today, over ${th['day_usd']:g}")
    order = {"alert": 0, "watch": 1}
    alerts.sort(key=lambda a: (order[a["level"]], a["scope"]))
    secs_all = [r["secs"] for r in rs if isinstance(r["secs"], (int, float))]
    total = dict(runs=len(rs), errors=sum(errored(r) for r in rs), usd=round(sum(r["usd"] for r in rs), 4), calls=sum(r["calls"] for r in rs), p50=pct(secs_all, 50), p95=pct(secs_all, 95), spent_today=spent_today,
                 human_waits=sum(g["answers"] for g in gates), wait_total=sum(g["total"] for g in gates), auto_approvals=sum(r["auto"] for r in rs))
    return dict(days=days, thresholds=th, total=total, steps=rows, gates=gates, trend=[dict(day=k, **v) for k, v in sorted(days_map.items())], alerts=alerts)
