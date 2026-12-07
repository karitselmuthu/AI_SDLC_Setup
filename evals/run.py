"""Evaluation of the agents' drafting with real model calls, scored from the run record each agent writes.

    python3 evals/run.py run [--case ID] [--repeat N] [--model haiku]   run the cases (default: all, once each); appends to evals/results.jsonl
    python3 evals/run.py compare                                        pass rates and cost per prompt version and model

Each case starts the real command-line agent in a fresh temporary workspace, answers every approval prompt with "y" (a test workspace, never a project), and reads the
run record (runs.jsonl): did the first draft pass the step's checks (no repair), did the step's checks end up met, how many calls, what it cost.
A change of prompt (the prompt version is a hash of the agent's docs/<agent>/*.md) or of model shows up as a new row group in `compare`.
A case in cases.json: id, agent, step, files (path inside the agent's workspace folder -> text), inputs (file name -> path of a repository file to copy and pass to the agent).
"""
import argparse
import collections
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
CODE = HERE.parent
RESULTS = HERE / "results.jsonl"


def run_case(case, model=None):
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
    env = dict(os.environ, SDLC_WORKSPACE=str(ws), SDLC_RUNS_LOG=str(ws / "runs.jsonl"), SDLC_CORRECTIONS_LOG=str(ws / "corrections.jsonl"),
               SDLC_BLOCK_UNMET="0", SDLC_SEPARATION="0")  # the harness answers "y" to everything and scores the drafts, so the approval rules are off in its scratch workspace
    if model:
        env[f"SDLC_MODEL_{case['agent'].upper()}"] = model
    t0 = time.time()
    try:
        subprocess.run([sys.executable, str(CODE / case["agent"] / "agent.py"), case["step"], *inputs], input="y\n" * 12, capture_output=True, text=True, env=env, timeout=1500)
    except subprocess.TimeoutExpired:
        pass
    rows = [json.loads(x) for x in (ws / "runs.jsonl").read_text().splitlines()] if (ws / "runs.jsonl").exists() else []
    ev = lambda name: [r for r in rows if r["event"] == name]
    start, end, comp = (ev("start") or [{}])[0], (ev("end") or [{}])[-1], ev("completion")
    return dict(t=time.strftime("%Y-%m-%dT%H:%M:%S"), case=case["id"], agent=case["agent"], step=case["step"], prompt_version=start.get("prompt_version", ""),
                model=model or start.get("model", "default"), repair_needed=bool(ev("repair") or ev("check_failed")), repairs=len(ev("repair")), final_met=bool(comp) and comp[-1]["met"],
                sections_missing=len(comp[-1]["sections_missing"]) if comp else None, calls=len(ev("model_call")), usd=round(sum(r.get("usd", 0) for r in ev("model_call")), 4),
                secs=round(time.time() - t0), outcome=end.get("outcome", "no record"))


def compare(results=RESULTS):
    groups = collections.defaultdict(list)
    for line in (results.read_text().splitlines() if results.exists() else []):
        r = json.loads(line)
        groups[(r["agent"], r["prompt_version"], r["model"])].append(r)
    if not groups:
        return "No results yet. Run: python3 evals/run.py run"
    out = [f"{'agent':10s} {'prompt':13s} {'model':8s} {'runs':>4s} {'first-draft pass':>17s} {'final met':>10s} {'avg calls':>9s} {'avg USD':>8s}"]
    for (agent, pv, model), rs in sorted(groups.items()):
        n = len(rs)
        out.append(f"{agent:10s} {pv:13s} {model:8s} {n:4d} {sum(not r['repair_needed'] for r in rs):>8d}/{n:<8d} {sum(bool(r['final_met']) for r in rs):>5d}/{n:<4d} {sum(r['calls'] for r in rs) / n:9.1f} {sum(r['usd'] for r in rs) / n:8.3f}")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["run", "compare"])
    ap.add_argument("--case")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--model", help="override the model for the agent under test (for example haiku)")
    a = ap.parse_args(argv)
    if a.cmd == "compare":
        print(compare())
        return
    cases = [c for c in json.loads((HERE / "cases.json").read_text()) if not a.case or c["id"] == a.case]
    for _ in range(a.repeat):
        for c in cases:
            r = run_case(c, a.model)
            with open(RESULTS, "a") as f:
                f.write(json.dumps(r) + "\n")
            print(json.dumps(r), flush=True)


if __name__ == "__main__":
    main()
