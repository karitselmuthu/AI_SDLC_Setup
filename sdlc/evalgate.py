"""What was evaluated, and whether that evaluation still describes what is being run or promoted. No model calls.

    python3 -m sdlc.evalgate manifest            print the versions of everything an evaluation depends on
    python3 -m sdlc.evalgate check [BASELINE]    exit 1 if the baseline was made with other prompts, tool policies, cases or model than the ones in this checkout
    python3 -m sdlc.evalgate status              the latest gate verdict, and whether it is current

The manifest is: each agent's prompt version, each tool policy hash, the hash of evals/cases.json, the model(s) evaluated and the code commit. `evals/run.py gate` writes it into
every report (evals/reports/), into evals/gate-status.json and into the baseline it saves. CI runs `check`; the Release agent runs `release_gate`, so the thing promoted is the thing evaluated."""
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import time
from datetime import date, datetime

if __package__ in (None, ""):  # run as a script: make the repository root importable
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from sdlc import core, providers  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
EVALS = ROOT / "evals"
AGENTS = ("triage", "architect", "coder", "qa", "review", "release", "sre")
WAIVER_MAX_DAYS, WAIVER_MIN_WORDS = 14, 12
AGENT_ENV = ("TRIAGE", "ARCHITECT", "CODER", "CODER_EDIT", "CODER_TEST", "QA", "QA_TEST", "REVIEW", "RELEASE", "SRE")  # the SDLC_MODEL_<NAME> settings (README: Choosing a model per agent)


AGENT_ENV_LOWER = tuple(a.lower() for a in AGENT_ENV)


def effective_models(env=None):
    """The model each agent will run on: its own SDLC_MODEL_<NAME>, else SDLC_MODEL, else "default" (the account's default model)."""
    env = os.environ if env is None else env
    return {a.lower(): env.get(f"SDLC_MODEL_{a}") or env.get("SDLC_MODEL") or "default" for a in AGENT_ENV}


def model_key(models):
    """One name for a model setup: the model when every agent uses the same one, else mix-<hash of the per-agent choices>. It names the baseline file."""
    vals = set(models.values())
    return next(iter(vals)) if len(vals) == 1 else "mix-" + hashlib.sha1("|".join(f"{k}={v}" for k, v in sorted(models.items())).encode()).hexdigest()[:8]


def sha(path):
    p = pathlib.Path(path)
    return hashlib.sha256(p.read_bytes()).hexdigest()[:12] if p.is_file() else ""


def git(*args):
    r = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return r.stdout.strip() if r.returncode == 0 else ""


def manifest(models=(), agent_models=None, provider=None):
    """The versions an evaluation is about. `models` are the names the agents were run with ("default" means the account's default model)."""
    try:
        policies = {n: a["policy"] for n, a in json.loads((ROOT / "sdlc" / "tool_registry.json").read_text())["agents"].items()}
    except (OSError, ValueError, KeyError):
        policies = {}
    dirty = git("status", "--porcelain", "--", "agents", "sdlc", "docs", "evals/cases.json")
    return dict(prompts={a: core.prompt_version(a) for a in AGENTS}, policies=policies, cases=sha(EVALS / "cases.json"), provider=provider or providers.name(), models=sorted(set(models)),
                agent_models=dict(agent_models or {}), commit=git("rev-parse", "--short", "HEAD"), dirty=bool(dirty))


def differences(saved, now, check_models=True):
    """What differs between a saved manifest and the current one, as sentences. A saved manifest of None means the baseline predates manifests."""
    if not saved:
        return ["the baseline has no manifest (it was saved before versions were recorded): run the gate again with --save-baseline"]
    out = []
    if saved.get("provider", "claude") != now.get("provider", "claude"):
        out.append(f"provider changed ({saved.get('provider', 'claude')} -> {now.get('provider', 'claude')})")
    for a, v in now["prompts"].items():
        if saved.get("prompts", {}).get(a) != v:
            out.append(f"{a} prompt changed ({saved.get('prompts', {}).get(a, 'not recorded')} -> {v})")
    for n, v in now["policies"].items():
        if saved.get("policies", {}).get(n) != v:
            out.append(f"tool policy of {n} changed ({saved.get('policies', {}).get(n, 'not recorded')} -> {v})")
    if saved.get("cases") != now["cases"]:
        out.append(f"the cases changed ({saved.get('cases', 'not recorded')} -> {now['cases']})")
    if check_models and now["models"] and sorted(saved.get("models", [])) != sorted(now["models"]):
        out.append(f"evaluated on {', '.join(saved.get('models', [])) or 'no recorded model'} but this run uses {', '.join(now['models'])}")
    if check_models and saved.get("agent_models") and now.get("agent_models"):  # per-agent choices: name the agents whose model differs
        for a, m in now["agent_models"].items():
            if saved["agent_models"].get(a, m) != m:
                out.append(f"{a} runs on {m} but was evaluated on {saved['agent_models'][a]}")
    return out


def baseline_for(model):
    """The baseline file for a model name: evals/baseline-<model>.json ("default" is the account's default model, what production runs); the first baseline, made on haiku, is evals/baseline.json."""
    named = EVALS / f"baseline-{model}.json"
    return EVALS / "baseline.json" if not named.exists() and model == "haiku" and (EVALS / "baseline.json").exists() else named  # the first baseline was made on haiku


def write_status(verdict, man, extra=None):
    """The latest gate result, tracked in git so a release can point at it. verdict: pass, regression or partial."""
    s = dict(at=time.strftime("%Y-%m-%dT%H:%M:%S"), verdict=verdict, manifest=man, **(extra or {}))
    (EVALS / "gate-status.json").write_text(json.dumps(s, indent=1) + "\n")
    return s


def waiver(path=None):
    """A person's temporary acceptance of an out-of-date or failed evaluation: evals/gate-waiver.json {by, reason, expires}. Returns (waiver, problem)."""
    p = pathlib.Path(path or os.environ.get("SDLC_EVAL_WAIVER") or EVALS / "gate-waiver.json")
    if not p.exists():
        return None, ""
    try:
        w = json.loads(p.read_text())
        exp = datetime.strptime(str(w["expires"]), "%Y-%m-%d").date()
    except (ValueError, KeyError, OSError):
        return None, "the evaluation waiver is not valid JSON with by, reason and an expires date (YYYY-MM-DD)"
    if not str(w.get("by", "")).strip() or len(str(w.get("reason", "")).split()) < WAIVER_MIN_WORDS:
        return None, f"the evaluation waiver needs a name and a reason of at least {WAIVER_MIN_WORDS} words"
    today = date.today()
    if exp < today:
        return None, f"the evaluation waiver by {w['by']} expired on {exp}"
    if (exp - today).days > WAIVER_MAX_DAYS:
        return None, f"an evaluation waiver can last at most {WAIVER_MAX_DAYS} days"
    return w, ""


def release_gate(model=None, baseline=None, status=None):
    """(state, evidence, what is needed) for the Release agent: OK, UNMET or MISSING. The evaluation must be current for the prompts, tool policies and cases in this checkout, made on the
    model that is being run, and its latest gate must have passed. A valid waiver makes it OK and says so."""
    eff = {} if model else effective_models()  # a model named by the caller is one model for every agent; otherwise read each agent's own setting
    model = model or model_key(eff)
    base = pathlib.Path(baseline or os.environ.get("SDLC_EVAL_BASELINE") or baseline_for(model))
    now = manifest(sorted(set(eff.values())) if eff else [model], eff)
    try:
        b = json.loads(base.read_text())
    except (OSError, ValueError):
        b = None
    problems = differences((b or {}).get("manifest"), now) if b else ["no evaluation baseline exists: run `python3 evals/run.py gate --save-baseline`"]
    try:
        st = json.loads(pathlib.Path(status or os.environ.get("SDLC_EVAL_STATUS") or EVALS / "gate-status.json").read_text())
    except (OSError, ValueError):
        st = None
    if st is None:
        problems.append("no evaluation gate result is recorded (evals/gate-status.json)")
    elif st.get("verdict") != "pass":
        problems.append(f"the latest evaluation gate result is '{st.get('verdict')}', not pass")
    elif differences(st.get("manifest"), now, check_models=False):
        problems.append("the latest passing gate was run on other prompts, tool policies or cases than these")
    if not problems:
        return "OK", f"evaluation current: baseline {b['date']}, gate passed {st['at'][:10]}, commit {st['manifest'].get('commit', '?')}, model {model}", ""
    w, bad = waiver()
    if w:
        return "OK", f"WAIVED by {w['by']} until {w['expires']}: {' '.join(str(w['reason']).split())[:120]} (without it: {'; '.join(problems)[:200]})", ""
    return ("MISSING" if b is None or st is None else "UNMET"), "; ".join(problems + ([bad] if bad else []))[:400], "run the evaluation gate on this model and save the baseline, or record a time-limited waiver"


if __name__ == "__main__":
    cmd = (sys.argv[1:] or ["manifest"])[0]
    if cmd == "manifest":
        print(json.dumps(manifest(), indent=1))
    elif cmd == "check":
        args = [a for a in sys.argv[2:] if not a.startswith("--")]
        base = pathlib.Path(args[0]) if args else EVALS / "baseline.json"
        saved = json.loads(base.read_text()).get("manifest") if base.exists() else None
        if saved is None and "--allow-unversioned" in sys.argv:  # ponytail: CI uses this until the first versioned baseline is saved; remove the flag from ci.yml then
            print(f"WARNING: {base.name} has no manifest, so nothing was compared. Run the gate with --save-baseline and remove --allow-unversioned from ci.yml.")
            sys.exit(0)
        d = differences(saved, manifest(), check_models=False)
        print("\n".join(d) or f"{base.name} matches the prompts, tool policies and cases in this checkout")
        sys.exit(1 if d else 0)
    elif cmd == "status":
        print(release_gate())
    else:
        sys.exit(__doc__)
