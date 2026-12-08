"""Evaluation of the agents' drafting with real model calls, scored from the run record each agent writes.

    python3 evals/run.py run [--case ID] [--repeat N] [--model haiku]   run the cases (default: all, once each); appends to evals/results.jsonl
    python3 evals/run.py compare                                        pass rates and cost per prompt version and model

Each case starts the real command-line agent in a fresh temporary workspace, answers every approval prompt with "y" (a test workspace, never a project), and reads the
run record (runs.jsonl): did the first draft pass the step's checks (no repair), did the step's checks end up met, how many calls, what it cost.
A change of prompt (the prompt version is a hash of the agent's docs/<agent>/*.md) or of model shows up as a new row group in `compare`.
A case in cases.json: id, agent, step, files (path inside the agent's workspace folder -> text), inputs (file name -> path of a repository file to copy and pass to the agent),
docs (file name -> text, written to the workspace's inputs folder and passed to the agent), repo (a scratch git repository: {"files": {...}, "changes": {...}}, committed, then
changed; passed as --repo, and "args" may use {repo}), and before (earlier steps to run first, each {"step", "docs", "args"}, so a step that needs approved earlier output can
be tested; only the last step, the one under test, is scored).
"""
import argparse
import collections
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
CODE = HERE.parent
RESULTS = HERE / "results.jsonl"


def make_repo(ws, spec):
    repo = ws / "repo"
    for rel, text in spec.get("files", {}).items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, check=True)
    repo.mkdir(exist_ok=True)
    git("init", "-q")
    git("add", "-A")
    git("-c", "user.name=eval", "-c", "user.email=eval@example.test", "commit", "-q", "--allow-empty", "-m", "base")
    for rel, text in spec.get("changes", {}).items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    return repo


def write_docs(ws, docs):
    out = []
    for name, text in docs.items():
        f = ws / "inputs" / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
        out.append(str(f))
    return out


def run_case(case, model=None, variant="", extra_env=None):
    ws = pathlib.Path(tempfile.mkdtemp(prefix=f"eval_{case['id']}_"))
    for rel, text in case.get("files", {}).items():
        f = ws / case["agent"] / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    inputs = []
    for name, src in case.get("inputs", {}).items():
        f = ws / "inputs" / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text((CODE / src).read_text())
        inputs.append(str(f))
    repo = make_repo(ws, case["repo"]) if case.get("repo") else None
    sub = lambda args: [str(repo) if a == "{repo}" else a for a in args]
    env = dict(os.environ, SDLC_WORKSPACE=str(ws), SDLC_RUNS_LOG=str(ws / "runs.jsonl"), SDLC_CORRECTIONS_LOG=str(ws / "corrections.jsonl"),
               SDLC_BLOCK_UNMET="0", SDLC_SEPARATION="0", **(extra_env or {}))  # the harness answers "y" to everything and scores the drafts, so the approval rules are off in its scratch workspace
    if model:
        env[f"SDLC_MODEL_{case['agent'].upper()}"] = model
    t0 = time.time()
    runs = [dict(step=b["step"], docs=b.get("docs", {}), args=b.get("args", [])) for b in case.get("before", [])] + [dict(step=case["step"], docs=case.get("docs", {}), args=case.get("args", []), inputs=inputs)]
    for r in runs:
        try:
            subprocess.run([sys.executable, str(CODE / "agents" / case["agent"] / "agent.py"), r["step"], *r.get("inputs", []), *write_docs(ws, r["docs"]), *sub(r["args"])], input="y\n" * 12,
                           capture_output=True, text=True, env=env, timeout=1500)
        except subprocess.TimeoutExpired:
            pass
    rows = [json.loads(x) for x in (ws / "runs.jsonl").read_text().splitlines()] if (ws / "runs.jsonl").exists() else []
    starts = [r["run"] for r in rows if r["event"] == "start"]
    rows = [r for r in rows if r["run"] == starts[-1]] if starts else rows  # score the step under test only
    ev = lambda name: [r for r in rows if r["event"] == name]
    start, end, comp = (ev("start") or [{}])[0], (ev("end") or [{}])[-1], ev("completion")
    found = None
    if case.get("expect"):  # planted problems the output should mention: regular expressions searched in the step's output document
        doc = ws / case["agent"] / "briefs" / case["output"]
        text = doc.read_text() if doc.exists() else ""
        found = sum(bool(re.search(p, text)) for p in case["expect"])
    return dict(t=time.strftime("%Y-%m-%dT%H:%M:%S"), variant=variant, found=found, expected=len(case.get("expect", [])) or None, subagents=len(ev("subagent_end")),
                tool_calls=len(ev("tool_call")), case=case["id"], agent=case["agent"], step=case["step"], prompt_version=start.get("prompt_version", ""),
                model=model or start.get("model", "default"), repair_needed=bool(ev("repair") or ev("check_failed")), repairs=len(ev("repair")), final_met=bool(comp) and comp[-1]["met"],
                sections_missing=len(comp[-1]["sections_missing"]) if comp else None, calls=len(ev("model_call")), usd=round(sum(r.get("usd", 0) for r in ev("model_call")), 4),
                secs=round(time.time() - t0), outcome=end.get("outcome", "no record"))


def compare(results=RESULTS):
    groups = collections.defaultdict(list)
    for line in (results.read_text().splitlines() if results.exists() else []):
        r = json.loads(line)
        groups[(r["agent"], r["prompt_version"], r["model"], r.get("variant", ""))].append(r)
    if not groups:
        return "No results yet. Run: python3 evals/run.py run"
    out = [f"{'agent':10s} {'prompt':13s} {'model':8s} {'variant':10s} {'runs':>4s} {'first-draft pass':>17s} {'final met':>10s} {'avg calls':>9s} {'avg USD':>8s} {'planted found':>14s}"]
    for (agent, pv, model, variant), rs in sorted(groups.items()):
        n = len(rs)
        fo = [r for r in rs if r.get("expected")]
        planted = f"{sum(r['found'] for r in fo)}/{sum(r['expected'] for r in fo)}" if fo else "-"
        out.append(f"{agent:10s} {pv:13s} {model:8s} {variant or '-':10s} {n:4d} {sum(not r['repair_needed'] for r in rs):>8d}/{n:<8d} {sum(bool(r['final_met']) for r in rs):>5d}/{n:<4d} "
                   f"{sum(r['calls'] for r in rs) / n:9.1f} {sum(r['usd'] for r in rs) / n:8.3f} {planted:>14s}")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["run", "compare"])
    ap.add_argument("--case")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--variant", default="", help="a label for this configuration, shown by compare (for example: subagents)")
    ap.add_argument("--env", action="append", default=[], metavar="KEY=VALUE", help="an environment variable for the agent under test (repeatable)")
    ap.add_argument("--model", help="override the model for the agent under test (for example haiku)")
    a = ap.parse_args(argv)
    if a.cmd == "compare":
        print(compare())
        return
    cases = [c for c in json.loads((HERE / "cases.json").read_text()) if not a.case or c["id"] == a.case]
    for _ in range(a.repeat):
        for c in cases:
            r = run_case(c, a.model, a.variant, dict(x.split("=", 1) for x in a.env))
            with open(RESULTS, "a") as f:
                f.write(json.dumps(r) + "\n")
            print(json.dumps(r), flush=True)


if __name__ == "__main__":
    main()
