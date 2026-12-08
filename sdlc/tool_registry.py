"""The one list of what every agent's model call may do: tools, allowed commands, permission mode and the denied patterns that apply to all, with the policy hash the run record
carries on every model call. The checked-in copy is tool_registry.json; a test fails when an agent's policy differs from it, so a change of permissions is a visible, reviewed diff.

    python3 -m sdlc.tool_registry            print the table
    python3 -m sdlc.tool_registry write      rewrite sdlc/tool_registry.json from the code (after a deliberate change)
    python3 -m sdlc.tool_registry check      exit 1 if the code differs from sdlc/tool_registry.json
"""
import importlib
import json
import pathlib
import subprocess
import sys

if __package__ in (None, ""):  # run as a script (python3 sdlc/tool_registry.py): make the repository root importable
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from sdlc import core  # noqa: E402

FILE = pathlib.Path(__file__).resolve().parent / "tool_registry.json"
MODULES = ("triage", "architect", "coder", "qa", "review", "release", "sre")


def registry():
    """The policies as the code defines them, read in a fresh interpreter: a run sets the allowed commands of the coder and QA test steps per repository, which is not part of the definition."""
    out = subprocess.run([sys.executable, "-m", "sdlc.tool_registry", "json"], capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL, cwd=str(FILE.parent.parent)).stdout
    return json.loads(out)


def _defined():
    for m in MODULES:
        importlib.import_module(f"agents.{m}.agent")  # each module registers its agents in core.AGENTS
    return dict(deny_for_all=core.DENY, agents={name: dict(tools=cfg["tools"], mode=cfg.get("mode", "default"), allow=cfg.get("allow", []), policy=core.policy_hash(cfg))
                                                  for name, cfg in sorted(core.AGENTS.items())
                                                  if name in MODULES or name.split("-")[0] in MODULES})  # only the seven agents' own configurations


def table(reg):
    rows = [f"{'agent':12s} {'mode':12s} {'policy':11s} tools / allowed commands"]
    for n, a in reg["agents"].items():
        rows.append(f"{n:12s} {a['mode']:12s} {a['policy']:11s} {a['tools']}" + (f"  allow: {', '.join(a['allow'])}" if a["allow"] else ""))
    return "\n".join(rows + ["", "Denied for every agent: " + ", ".join(reg["deny_for_all"])])


def differences(reg, saved):
    out = []
    for n in sorted(set(reg["agents"]) | set(saved.get("agents", {}))):
        if reg["agents"].get(n) != saved.get("agents", {}).get(n):
            out.append(f"{n}: code {reg['agents'].get(n)} but tool_registry.json {saved.get('agents', {}).get(n)}")
    if reg["deny_for_all"] != saved.get("deny_for_all"):
        out.append("the deny list for all agents differs")
    return out


if __name__ == "__main__":
    cmd = (sys.argv[1:] or ["show"])[0]
    reg = _defined() if cmd == "json" else registry()
    if cmd == "json":
        print(json.dumps(reg))
    elif cmd == "write":
        FILE.write_text(json.dumps(reg, indent=1, sort_keys=True) + "\n")
        print(f"wrote {FILE.name}")
    elif cmd == "check":
        d = differences(reg, json.loads(FILE.read_text()) if FILE.exists() else {})
        print("\n".join(d) or "tool_registry.json matches the code")
        sys.exit(1 if d else 0)
    else:
        print(table(reg))
