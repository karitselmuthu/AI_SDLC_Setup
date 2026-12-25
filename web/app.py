#!/usr/bin/env python3
"""Web page for the Architect, Coder, Review and QA agents (local, standard library only).

  python web/app.py [--port 8765] [--no-open]

A person enters the project information once, then follows four tracks (Architect 12 steps, Coder 9, Review 9, QA 10), and approves or sends
back each draft in the browser. The page does NOT replace the agents or their guardrails: every step still runs as the same CLI process
(`agents/architect/agent.py`, `agents/coder/agent.py`, `agents/review/agent.py`, `agents/qa/agent.py`) in a per-project workspace (SDLC_WORKSPACE), and the page only answers the `approve? [y/N]` prompt
when a person clicks. Status comes from the approvals ledger (the same check the agents use), never from what a model says.

Safety: it listens on 127.0.0.1 only, checks the Host and Origin headers, and needs a random token (embedded in the page) on every change,
so another web page in your browser cannot approve anything. Nothing here is a login: anyone who can use this computer's browser session
can approve. Documents are served only from a fixed list of file names inside the project.
"""
import base64
import hashlib
import hmac
import json
import os
import pathlib
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = pathlib.Path(__file__).resolve().parent.parent
APPROVAL_POLICY = ROOT / "docs" / "approval-policy.json"  # which steps need a person (sdlc/core.py: approval tiers)
sys.path.insert(0, str(ROOT))
from agents.architect import agent as architect_agent, baseline  # noqa: E402
from agents.coder import agent as coder_agent, handoff  # noqa: E402
from agents.qa import agent as qa_agent  # noqa: E402
from agents.release import agent as release_agent  # noqa: E402
from agents.sre import agent as sre_agent  # noqa: E402
from agents.triage import agent as triage_agent  # noqa: E402
from sdlc import workflow  # noqa: E402
from agents.review import agent as review_agent  # noqa: E402
from sdlc import audit  # noqa: E402
from sdlc import chain  # noqa: E402
from sdlc import skipplan  # noqa: E402
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import metrics  # noqa: E402  (web/metrics.py: metrics and alerts from the run records)
from sdlc import tool_registry  # noqa: E402  (tool_registry.py at the project root: what every agent's model call may do)
import notify  # noqa: E402  (web/notify.py: email notices)
import users  # noqa: E402  (web/users.py: sign-in, sessions, the two kinds of user)
from http.cookies import SimpleCookie  # noqa: E402
from agents.coder import adapters  # noqa: E402

PROJECTS = pathlib.Path(os.environ.get("SDLC_PROJECTS") or ROOT / "projects")
MODS = {"architect": architect_agent, "coder": coder_agent, "review": review_agent, "qa": qa_agent, "release": release_agent, "sre": sre_agent, "triage": triage_agent}
users.ROLES = {a: sorted({users.short(r) for s in m.STEPS.values() for r in s[2]}) for a, m in MODS.items()}  # the roles each agent's steps ask for, so an approver can be limited to some of them
NEVER_AUTO = {("release", "promote"), ("sre", "remediate")}  # "Run all" never starts a production change; a person starts it, then authorizes the exact commands
ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,70}$")
UPLOAD_EXT = {".md", ".txt", ".pdf", ".png", ".jpg", ".jpeg", ".csv", ".json", ".jsonl", ".log", ".yaml", ".yml", ".html"}
DOC_KINDS = ("profile", "aws", "waiver", "issues", "meeting", "release", "sre", "evidence", "incident", "allowlist", "policy", "recovery")
MAX_UPLOAD = 5_000_000
MAX_BODY = 12_000_000
TOKEN = secrets.token_urlsafe(24)
# Scripts and agents that drive the page use this token instead, so the record can tell a click on the page from a driver.
# It is a label, not a login: the file is readable by anyone who can read this folder.
OPERATOR_TOKEN = secrets.token_urlsafe(24)
def operator_token_file():
    return pathlib.Path(os.environ.get("SDLC_OPERATOR_TOKEN_PATH") or ROOT / "web" / ".operator-token")
LOCK = threading.RLock()

LABELS = {
    "architect": {"qualify": "Qualify the opportunity", "discover": "Discover requirements", "assess": "Assess the current environment",
                  "options": "Solution options", "design": "Target architecture", "fit": "Enterprise fit (security, compliance)",
                  "delivery": "Delivery approach", "economics": "Rough-order-of-magnitude estimate", "proposal": "Proposal package",
                  "discuss": "Client discussion pack", "record": "Record the client meeting", "handoff": "Solution baseline handoff"},
    "coder": {"understand": "Understand the work", "survey": "Inspect the repository and detect the stack", "inspect": "Inspect the repository", "detect": "Detect the technology stack",
              "plan": "Plan the change", "implement": "Implement the change", "tests": "Developer tests and local checks",
              "review": "Review the change", "pr": "Prepare the pull request", "handoff": "Human handoff to the reviewer"},
    "review": {"context": "Establish review context", "correctness": "Correctness and design fit", "interfaces": "Interfaces and compatibility",
               "security": "Security and privacy", "reliability": "Reliability and performance", "accessibility": "Accessibility and usability",
               "cost": "Cost and compliance implications", "verify": "Verify the findings", "report": "Findings and scorecard",
               "disposition": "Disposition of Critical and High findings"},
    "qa": {"usecases": "Use-case audit (optional)", "riskplan": "Scope and risk plan", "testplan": "Test coverage and cases", "scope": "Review requirements and scope", "risk": "Assess quality risk", "coverage": "Select test coverage", "design": "Design scenarios and data",
           "automate": "Create automated tests", "execute": "Execute and analyze tests", "explore": "Exploratory and regression testing",
           "nonfunctional": "Non-functional quality", "defects": "Report and track defects", "recommend": "Quality recommendation"},
    "release": {"request": "Receive the release request", "readiness": "Check release readiness", "plan": "Prepare the release plan", "provenance": "Verify artifact and provenance",
                "config": "Validate target configuration", "promote": "Execute authorized promotion", "monitor": "Monitor rollout health", "rollback": "Roll back or recover",
                "close": "Close the release"},
    "triage": {"import": "Import issues", "intake": "Import issues and score readiness", "readiness": "Score readiness", "prioritize": "Prioritize and propose scope", "scope": "Approve scope"},
    "sre": {"context": "Service: establish context", "health": "Service: observe health", "risks": "Service: detect risks", "triage": "Incident: triage",
            "recommend": "Incident: recommend actions", "remediate": "Incident: authorized remediation", "updates": "Incident: updates", "recovery": "Incident: recovery and closure",
            "review": "Incident: learn and improve"}}
SOURCE_STEPS = {"qualify", "discover", "assess", "options", "fit", "economics", "proposal"}  # architect steps that read the source documents
READABLE = {"architect": {v[1] for v in architect_agent.STEPS.values()},
            "coder": {v[1] for v in coder_agent.STEPS.values()} | {"change.diff", "handoff-decisions.log"},
            "review": {v[1] for v in review_agent.STEPS.values()} | {"change.diff", "review-areas.md"},
            "qa": {v[1] for v in qa_agent.STEPS.values()},
            "release": {v[1] for v in release_agent.STEPS.values()},
            "triage": {v[1] for v in triage_agent.STEPS.values()},
            "sre": {v[1] for v in sre_agent.STEPS.values()} | {"review-facts.md"}}


# ------------------------------------------------------------------------------------------------ projects

def pdir(pid):
    if not ID.match(pid or ""):
        raise KeyError("no such project")
    d = PROJECTS / pid
    if not (d / "project.json").exists():
        raise KeyError("no such project")
    return d


def load(pid):
    return json.loads((pdir(pid) / "project.json").read_text())


def save(pid, data):
    with LOCK:
        (pdir(pid) / "project.json").write_text(json.dumps(data, indent=1))


def safe_name(name):
    return re.sub(r"[^A-Za-z0-9._-]", "_", pathlib.Path(name or "").name)[:80]


PRESETS = {"full": ("Full run: every stage", None),
           "repo": ("I only have a repository: use-case audit and QA", ["qa"]),
           "ticket": ("I have a ticket and a repository: Coder, QA and Review", ["coder", "qa", "review"]),
           "docs": ("I only have documents: Work Intake and Architect", ["triage", "architect"])}


def create(data):
    name, desc = (data.get("name") or "").strip(), (data.get("description") or "").strip()
    if not 1 <= len(name) <= 80:
        raise ValueError("Give the project a name (up to 80 characters).")
    if len(desc) < 10:
        raise ValueError("Describe the project in at least a sentence: what it does, for whom, any constraints you know.")
    kind = data.get("kind") or "new"
    if kind not in ("new", "existing"):
        raise ValueError("The project is either new or existing.")
    flow = data.get("workflow") or "v1"
    if flow not in ("v1", "v2"):
        raise ValueError("The workflow is v1 (every step) or v2 (grouped stages).")
    preset = data.get("preset") or "full"
    if preset not in PRESETS:
        raise ValueError("Unknown starting point. Choose one of: " + ", ".join(PRESETS) + ".")
    pid = (re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "project") + "-" + secrets.token_hex(2)
    d = PROJECTS / pid
    for sub in ("inputs", "architect/briefs", "architect/baseline", "coder/briefs", "qa/briefs"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    (d / "inputs/project-brief.md").write_text(
        f"# Project description (supplied by the user)\n\nSource: entered on the web page by the user. Nothing else is known about the client, "
        f"the industry, the environment, the budget or the timeline unless a document says so. Anything not stated here is not known.\n\n## {name}\n\n{desc}\n")
    p = dict(id=pid, name=name, description=desc, kind=kind, created=datetime.now(timezone.utc).isoformat(timespec="seconds"), repo="", ticket=False,
             checks=[], note="", docs=[dict(name="project-brief.md", kind="source")], run_agents=PRESETS[preset][1], workflow=flow)
    (d / "project.json").write_text(json.dumps(p, indent=1))
    return p


def add_doc(pid, data):
    p, d = load(pid), pdir(pid)
    name = safe_name(data.get("name"))
    if pathlib.Path(name).suffix.lower() not in UPLOAD_EXT:
        raise ValueError(f"Files of type '{pathlib.Path(name).suffix or 'none'}' are not accepted. Use: {', '.join(sorted(UPLOAD_EXT))}.")
    if name in ("project-brief.md", "ticket.md", "project.json"):
        raise ValueError("That file name is reserved. Rename the file.")
    raw = base64.b64decode(data["b64"], validate=True) if data.get("b64") else (data.get("text") or "").encode()
    if not raw:
        raise ValueError("The file is empty.")
    if len(raw) > MAX_UPLOAD:
        raise ValueError("The file is larger than 5 MB.")
    kind = data.get("kind") if data.get("kind") in DOC_KINDS else "source"
    (d / "inputs" / name).write_bytes(raw)
    p["docs"] = [x for x in p["docs"] if x["name"] != name] + [dict(name=name, kind=kind)]
    save(pid, p)
    return p


GITHUB = re.compile(r"^https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$")


def clone_repo(pid, p, url):
    """Copy a GitHub repository into the project folder, with the git login this computer already has. No token is asked for or stored, and nothing is pushed."""
    m = GITHUB.match((url or "").strip())
    if not m:
        raise ValueError("Give the address as https://github.com/owner/name.")
    if p["repo"]:
        raise ValueError("This project already has a repository set.")
    dest = pdir(pid) / "repo"
    if dest.exists():
        raise ValueError("A repository folder already exists for this project.")
    r = subprocess.run(["git", "clone", "-q", "--", f"https://github.com/{m.group(1)}/{m.group(2)}.git", str(dest)], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                       env=dict(os.environ, GIT_TERMINAL_PROMPT="0"), timeout=300)
    if r.returncode:
        shutil.rmtree(dest, ignore_errors=True)
        raise ValueError("Could not copy the repository (is it private, and is this computer logged in to GitHub?): " + r.stderr.strip()[-300:])
    p["repo"], p["github"] = str(dest.resolve()), f"{m.group(1)}/{m.group(2)}"


def github_issues(pid, p):
    """Open issues of the project's GitHub repository (read-only, by the gh program), saved as an issues file for Work Intake."""
    if not p.get("github"):
        raise ValueError("Copy the repository from GitHub first.")
    r = subprocess.run(["gh", "issue", "list", "--repo", p["github"], "--state", "open", "--limit", "100", "--json", "number,title,body,author"],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
    if r.returncode:
        raise ValueError("Could not read the issues (is gh installed and logged in?): " + r.stderr.strip()[-300:])
    rows = [dict(id=f"GH-{i['number']}", title=i["title"], description=i.get("body") or "", requester=(i.get("author") or {}).get("login", "")) for i in json.loads(r.stdout)]
    if not rows:
        raise ValueError("The repository has no open issues.")
    (pdir(pid) / "inputs/github-issues.json").write_text(json.dumps(rows, indent=1))
    p["docs"] = [x for x in p["docs"] if x["name"] != "github-issues.json"] + [dict(name="github-issues.json", kind="issues")]
    return len(rows)


README_HEADS = re.compile(r"(?i)^(scope|limitations?|known (issues|limitations)|to-?do|roadmap|future work|not (yet )?supported)\b")


def readme_sections(text):
    """[(heading, body)] for the README sections that state scope, limits or open work, copied word for word. Nothing is added."""
    lines, out, i = text.splitlines(), [], 0
    while i < len(lines):
        m = re.match(r"(#{1,6})\s+(.*?)\s*#*\s*$", lines[i])
        if m and README_HEADS.match(m.group(2)):
            j = i + 1
            while j < len(lines) and not (re.match(r"(#{1,6})\s", lines[j]) and len(re.match(r"#+", lines[j]).group(0)) <= len(m.group(1))):
                j += 1
            body = "\n".join(lines[i + 1:j]).strip()
            if body:
                out.append((m.group(2).strip(), body))
            i = j
        else:
            i += 1
    return out


def readme_issues(pid, p):
    """The repository's README is the backlog when there are no issues: each scope, limitation or roadmap section becomes one item for Work Intake."""
    if not p["repo"]:
        raise ValueError("Set or copy the repository first.")
    readme = next((f for f in sorted(pathlib.Path(p["repo"]).glob("*")) if f.is_file() and f.name.lower().startswith("readme")), None)
    secs = readme_sections(readme.read_text(errors="ignore")) if readme else []
    if not secs:
        raise ValueError("The README has no Scope, Limitations, Known issues, To do or Roadmap section.")
    rows = [dict(id=f"README-{n}", title=f"Close the gaps stated in the README section '{h}'", description=b, requester=readme.name) for n, (h, b) in enumerate(secs, 1)]
    (pdir(pid) / "inputs/readme-scope.json").write_text(json.dumps(rows, indent=1))
    p["docs"] = [x for x in p["docs"] if x["name"] != "readme-scope.json"] + [dict(name="readme-scope.json", kind="issues")]
    return len(rows)


def draft_ticket(pid, p, by):
    """The first build ticket for a new project, assembled by code (no model) from the approved architect baseline. The person who clicks is the approver."""
    st = next(x for x in steps_status(pid, "architect") if x["name"] == "handoff")
    reqs = pdir(pid) / "architect" / "briefs" / "requirements.md"
    if st["status"] != "approved" or not reqs.exists():
        raise ValueError("Approve the Architect handoff first: the first ticket is built from the approved requirements.")
    rows = [re.sub(r"\s+", " ", l).strip() for l in reqs.read_text().splitlines() if re.match(r"\|\s*R-\d{3}\s*\|", l)]
    if not rows:
        raise ValueError("The requirements list no R-nnn requirement, so there is nothing to build a ticket from.")
    crit = "\n".join(f"- {c[0]}: {c[1]}. Acceptance: {c[-1]}" for c in (r.strip("| ").split(" | ") for r in rows))
    ticket_status = (f"Auto-authorized by local automation on {datetime.now(timezone.utc):%Y-%m-%d}; no human approved this ticket"
                     if by == "auto:local" else f"Approved by {by} on {datetime.now(timezone.utc):%Y-%m-%d}")
    (pdir(pid) / "inputs/ticket.md").write_text(
        f"# Ticket: build the first version of {p['name']}\n\nStatus: {ticket_status} (drafted from the Architect baseline)\n\n"
        f"## Description\n{p['description']}\n\nBuild the first version in the empty repository, covering the requirements below. Requirements marked as depending on an open question "
        f"(Q-numbers) are built only as far as the baseline allows; record what you assume.\n\n## Acceptance criteria\n{crit}\n")
    return True


def settings(pid, data):
    p = load(pid)
    try:
        apply_settings(pid, data, p)
    finally:
        save(pid, p)  # what was done before an error is kept, so a copied repository is never left unrecorded
    return p


def apply_settings(pid, data, p):
    if "auto_approve" in data:
        if not isinstance(data["auto_approve"], bool):
            raise ValueError("Local automatic approval must be true or false.")
        p["auto_approve"] = data["auto_approve"]
    if "approval_policy" in data:
        if not isinstance(data["approval_policy"], bool):
            raise ValueError("The approval policy setting must be true or false.")
        p["approval_policy"] = data["approval_policy"]
    if "repo" in data:
        repo = (data["repo"] or "").strip()
        if repo:
            r = pathlib.Path(repo).expanduser()
            if not r.is_dir() or subprocess.run(["git", "-C", str(r), "rev-parse", "--is-inside-work-tree"], capture_output=True, text=True,
                                                stdin=subprocess.DEVNULL).stdout.strip() != "true":
                raise ValueError("The repository path must be an existing folder that is a git repository.")
            repo = str(r.resolve())
        p["repo"] = repo
    if data.get("create_repo"):
        if p["repo"]:
            raise ValueError("This project already has a repository set.")
        r = pdir(pid) / "repo"
        r.mkdir(exist_ok=True)
        (r / "README.md").write_text(f"# {p['name']}\n\nCreated by the pipeline as an empty starting point. The Coder builds here, on its own branch.\n")
        git = ["git", "-C", str(r), "-c", "user.name=SDLC pipeline", "-c", "user.email=pipeline@localhost"]
        for args in (["init", "-q"], ["add", "README.md"], ["commit", "-q", "-m", "Start the project"]):
            subprocess.run(git + args, check=True, capture_output=True, stdin=subprocess.DEVNULL)
        p["repo"] = str(r.resolve())
    if data.get("clone_url"):
        clone_repo(pid, p, data["clone_url"])
    if data.get("github_issues"):
        data["_n"] = github_issues(pid, p)
    if data.get("readme_scope"):
        readme_issues(pid, p)
    if data.get("draft_ticket"):
        by = (data.get("approved_by") or "").strip()
        if len(by) < 2:
            raise ValueError("Give your name: you are approving this ticket.")
        p["ticket"] = draft_ticket(pid, p, by) or p["ticket"]
    if data.get("ticket_from_scope"):
        use_scope_ticket(pid, p, str(data["ticket_from_scope"]))
    if "ticket_text" in data:
        text = (data["ticket_text"] or "").strip()
        if text:
            (pdir(pid) / "inputs/ticket.md").write_text(text + "\n")
        p["ticket"] = bool(text) or p["ticket"]
    if "run_agents" in data:
        v = data["run_agents"]
        bad = [] if v is None else [x for x in v if x not in AGENT_ORDER]
        if v is not None and (not v or bad or not isinstance(v, list)):
            raise ValueError("Choose at least one agent from: " + ", ".join(AGENT_ORDER) + ".")
        p["run_agents"] = None if v is None else [x for x in AGENT_ORDER if x in v]
    if "hidden" in data:
        p["hidden"] = bool(data["hidden"])
    if "not_needed" in data:
        bad = [x for x in data["not_needed"] if x not in OPTIONAL_STAGES]
        if bad:
            raise ValueError(f"Only {' and '.join(OPTIONAL_STAGES)} can be marked as not needed.")
        p["not_needed"] = [x for x in OPTIONAL_STAGES if x in data["not_needed"]]
    if "budget_usd" in data:
        raw = str(data["budget_usd"] or "").strip().lstrip("$")
        try:
            val = float(raw) if raw else 0.0
        except ValueError:
            raise ValueError("The budget must be a number of US dollars, or empty for no limit.") from None
        if not 0 <= val <= 100000:
            raise ValueError("The budget must be between 0 and 100000 US dollars.")
        p["budget_usd"] = round(val, 2) or None
    if "actions" in data:
        p["actions"] = [c.strip()[:200] for c in data["actions"] if isinstance(c, str) and c.strip()][:5]
    if "qa_container" in data:
        p["qa_container"] = bool(data["qa_container"])
    if "checks" in data:
        p["checks"] = [c.strip()[:200] for c in data["checks"] if isinstance(c, str) and c.strip()][:10]


# ------------------------------------------------------------------------------------------------ status

def classify(problems):
    """The ledger's own verdict for one step, as (code, text)."""
    text = " | ".join(problems)
    if not problems:
        return "approved", "Approved"
    if "not produced" in text:
        return "todo", "Not started"
    if "not approved" in text:
        return "draft", "Draft written, waiting for approval"
    if "awaiting sign-off" in text:
        return "partial", "Waiting for: " + ", ".join(m.split(" (")[0] for m in re.findall(r"awaiting sign-off from ([^(]*\([^)]*\))", text))
    if "edited after" in text:
        return "edited", "Edited after it was approved: run it again"
    return "stale", "Out of date: an earlier step was approved again"


# The pipeline as drawn in SDLC_AI.png: agent, SDLC stage, what the agent does and the human checkpoint. QA comes before Review; Release needs both.
PIPELINE = [("triage", "Work Intake Agent", "Plan", "Scores issue readiness", "Product owner approves scope"),
            ("architect", "Architect Agent", "Design", "Drafts the spec", "Tech lead signs off on design"),
            ("coder", "Coding Agent", "Build", "Writes code, opens the PR", "Auto retry: loops until all checks pass (bounded here, then a person decides)"),
            ("qa", "QA Agent", "Test", "Writes and runs tests", "Auto retry: failing checks are rerun to expose flaky ones"),
            ("review", "Review Agent", "Review", "First-pass PR review", "Engineer approves the PR"),
            ("release", "Release Agent", "Deploy", "Rolls out behind flags", "Release manager approves the production release"),
            ("sre", "SRE Agent", "Operate", "Watches SLOs, triages incidents", "On-call engineer owns incidents")]


NOTES = {"new": {"triage": "Not required for a new project: there is no backlog to sort yet. Open it only if you already have issues.",
                 "sre": "Not required yet: it starts after the first release, because there is nothing to watch before then."},
         "existing": {}}


OPTIONAL_STAGES = ("triage", "sre")  # a person may mark these as not needed for a project; the others always apply


AGENT_ORDER = tuple(g[0] for g in PIPELINE)


def skipped(p, run=True, only=None):
    """The stages a project does not need, with why: those its kind leaves out, the ones a person marked as not needed, and (when run is true) the agents left
    out of the chosen run. `only` overrides the stored choice for one run."""
    out = dict(NOTES.get(p.get("kind", "existing"), {}))
    for a in p.get("not_needed", []):
        out.setdefault(a, "Left out: this project was marked as not needing it.")
    sel = only if only is not None else p.get("run_agents")
    if run and sel is not None:
        for a in AGENT_ORDER:
            if a not in sel:
                out.setdefault(a, "Not in this run: you chose which agents to run.")
    return out


# ---- what each agent needs, in one place: the page's inputs panel, the check before a run and the docs all read this -----------------------------------

_doc = lambda kind: (lambda p: any(x["kind"] == kind for x in p["docs"]))
_file = lambda agent, name: (lambda p: (pdir(p["id"]) / agent / "briefs" / name).exists())
_flag = lambda key: (lambda p: bool(p.get(key)))
_REPO = dict(key="repo", label="The repository: a folder on this computer, or a GitHub address to copy", how=dict(type="repo"), check=_flag("repo"))
_TICKET = dict(key="ticket", label="The approved ticket (status, description, acceptance criteria)", how=dict(type="ticket"), check=_flag("ticket"))
_audit = lambda p: any(s["name"] == "usecases" and s["status"] == "approved" for s in steps_status(p["id"], "qa"))  # an approved use-case audit stands in for a ticket in QA's scope step
_QA_TICKET = {**_TICKET, "label": "The approved ticket, or an approved use-case audit of the repository (QA step 0)", "check": lambda p: bool(p.get("ticket")) or _audit(p)}
_in = lambda base, **kw: {**base, "required": kw.pop("required", True), **kw}
INPUTS = {
    "triage": [dict(key="issues", label="Issues: a csv, json or markdown file (or use the README scope or the repository's open issues)", required=True, needed_for="import",
                    how=dict(type="doc", kind="issues"), check=_doc("issues"))],
    "architect": [dict(key="brief", label="Source documents: the brief, RFP or requirements", required=True, needed_for="qualify to proposal", how=dict(type="doc", kind="source"), check=_doc("source")),
                  dict(key="meeting", label="Client meeting notes (or a note saying there was no meeting)", required=False, needed_for="record", how=dict(type="doc", kind="meeting"), check=_doc("meeting")),
                  dict(key="scope", label="The approved Work Intake scope", required=False, needed_for="every step (the design follows the agreed scope)", supplied_by="triage",
                       check=lambda p: bool(approved_scope(p["id"])))],
    "coder": [_in(_REPO, needed_for="every step"), _in(_TICKET, needed_for="understand"),
              dict(key="checks", label="Check commands to run (otherwise chosen from the detected stack)", required=False, needed_for="tests and review", how=dict(type="checks"), check=_flag("checks")),
              dict(key="baseline", label="The approved Architect baseline", required=False, needed_for="understand", supplied_by="architect", check=_file("architect", "solution-baseline.md"))],
    "qa": [_in(_REPO, needed_for="every step except recommend"), _in(_QA_TICKET, needed_for="scope"),
           dict(key="checks", label="Check commands to run (otherwise chosen from the detected stack)", required=False, needed_for="execute", how=dict(type="checks"), check=_flag("checks")),
           dict(key="change", label="The change details (pull request text)", required=False, needed_for="scope", supplied_by="coder", check=_file("coder", "pull-request.md"))],
    "review": [_in(_REPO, needed_for="every step"), _in(_TICKET, needed_for="context"),
               dict(key="change", label="The change details (pull request text)", required=False, needed_for="context", supplied_by="coder", check=_file("coder", "pull-request.md")),
               dict(key="waiver", label="The tech lead's decisions on Critical and High findings (a JSON file)", required=False, needed_for="disposition", how=dict(type="doc", kind="waiver"), check=_doc("waiver"))],
    "release": [dict(key="request", label="The release request: artifact, version, commit, environment, window, rollback criteria", required=True, needed_for="request", how=dict(type="doc", kind="release"), check=_doc("release")),
                _in(_REPO, needed_for="provenance to rollback"),
                dict(key="aws", label="A deployment profile, local Docker or AWS Lambda (the code then generates the commands)", required=False, needed_for="plan", how=dict(type="doc", kind="profile"),
                     check=lambda p: any(x["kind"] in ("aws", "profile") for x in p["docs"])),
                dict(key="qa_evidence", label="The QA recommendation", required=False, needed_for="readiness", supplied_by="qa", check=_file("qa", "qa-recommendation.md")),
                dict(key="review_evidence", label="The Review disposition record", required=False, needed_for="readiness", supplied_by="review", check=_file("review", "disposition-record.md"))],
    "sre": [dict(key="service", label="The service catalog entry (add runbooks, SLOs and alert rules the same way)", required=True, needed_for="context", how=dict(type="doc", kind="sre"), check=_doc("sre")),
            dict(key="evidence", label="A metrics snapshot: a .csv with time, metric, value", required=True, needed_for="health", how=dict(type="doc", kind="evidence"), check=_doc("evidence")),
            dict(key="incident", label="The incident note", required=True, needed_for="triage", how=dict(type="doc", kind="incident"), check=_doc("incident")),
            dict(key="policy", label="A remediation policy (only to authorize an action)", required=False, needed_for="remediate", how=dict(type="doc", kind="policy"), check=_doc("policy")),
            dict(key="allowlist", label="A remediation allowlist (only to authorize an action)", required=False, needed_for="remediate", how=dict(type="doc", kind="allowlist"), check=_doc("allowlist"))],
}


def inputs_for(p, sel=None, tracks=None):
    """What the chosen agents need, each input as provided, missing (required), optional, or supplied by an earlier agent in the same run. `blocking` lists the required
    inputs of the agent the run would start now: later agents' inputs are shown but only pause the run when it gets there, as before. sel None is the full run."""
    sk = skipped(p, run=False)
    issues = any(x["kind"] == "issues" for x in p["docs"])
    chosen = [a for a in AGENT_ORDER if (a in sel if sel is not None else a not in sk and a != "sre" and (a != "triage" or issues))]
    done = lambda a: (lambda t: bool(t and t["total"] and t["approved"] + t["skipped"] >= t["total"]))(
        (tracks or {}).get(a) or (lambda st: dict(total=len(st), approved=sum(s["status"] == "approved" for s in st), skipped=sum(s["status"] == "skipped" for s in st)))(counted(steps_status(p["id"], a))))
    first = next((a for a in chosen if a != "sre" and not done(a)), None) or next((a for a in chosen if a == "sre"), None)
    names = {g[0]: g[1] for g in PIPELINE}
    rows, blocking = [], []
    for a in chosen:
        items = []
        for spec in INPUTS[a]:
            ok = spec["check"](p)
            by = spec.get("supplied_by", "")
            later = not ok and by in chosen and chosen.index(by) < chosen.index(a)
            status = "provided" if ok else f"supplied by {names[by]} in this run" if later else "missing" if spec["required"] else "optional"
            items.append(dict(key=spec["key"], label=spec["label"], required=spec["required"], needed_for=spec.get("needed_for", ""), how=spec.get("how"), status=status, supplied_by=by))
            if a == first and spec["required"] and not ok:
                blocking.append(f"{names[a]}: {spec['label']}")
        rows.append(dict(agent=a, name=names[a], first=a == first, inputs=items))
    return dict(selection=sel, agents=rows, blocking=blocking, first=first)


def pipeline(p):
    def roles(agent):
        mod = MODS.get(agent)
        names = []
        for v in (mod.STEPS.values() if mod else []):
            for r in (v[2] if isinstance(v[2], list) else [v[2]]):
                n = r.split(" (")[0]
                if n not in names:
                    names.append(n)
        return names
    return [dict(agent=a, name=n, stage=st, does=d, checkpoint=c, built=a in MODS, signers=roles(a), note=skipped(p).get(a, ""), required=a not in skipped(p)) for a, n, st, d, c in PIPELINE]


def briefs_of(pid, agent, step=None):
    """Where a step's files are. The SRE service record is shared; each SRE incident has its own folder, and the selected one is used. None: no incident yet."""
    d = pdir(pid) / agent
    if agent != "sre":
        return d / "briefs"
    if step in sre_agent.SERVICE_STEPS:
        return d / "service" / "briefs"
    inc = load(pid).get("incident")
    return d / "incidents" / inc / "briefs" if inc and (d / "incidents" / inc / "incident.json").exists() else None


def retire_operator_token_file():
    """Once users exist the operator token is no longer left on disk (unless SDLC_OPERATOR_TOKEN_FILE=1 keeps it for local test drivers); an administrator issues one when needed."""
    if os.environ.get("SDLC_OPERATOR_TOKEN_FILE") != "1":
        operator_token_file().unlink(missing_ok=True)


def issue_operator_token():
    """A new operator token, replacing the old one at once. It is returned to the administrator and written to disk only in the keep-the-file mode."""
    global OPERATOR_TOKEN
    OPERATOR_TOKEN = secrets.token_urlsafe(24)
    if os.environ.get("SDLC_OPERATOR_TOKEN_FILE") == "1":
        operator_token_file().write_text(OPERATOR_TOKEN)
        operator_token_file().chmod(0o600)
    return OPERATOR_TOKEN


def me(user):
    """Who the page is talking to. While no user exists the page is in its older open mode and says how to create the first administrator."""
    if not users.exists():
        return dict(auth=False, setup="No users exist, so anyone who can open this page can do everything. Create an administrator: python3 web/users.py add NAME --admin")
    return dict(auth=True, user=dict(users.public(user), label=users.label(user)) if user else None, separation=os.environ.get("SDLC_SEPARATION", "1") != "0")


def audit_view(q, limit=500):
    """The audit rows of the page itself and of every project, newest first, filtered by project ('' page-level only is 'page'), kind, actor, text and dates (UTC, YYYY-MM-DD),
    with whether each log's hash chain is intact. Read-only; `q` is a dict of single strings."""
    sources = [("page", audit.path())] + [(f.parent.name, f.parent / "audit.jsonl") for f in sorted(PROJECTS.glob("*/project.json"))]
    want = q.get("project") or ""
    rows, chains = [], {}
    for name, f in sources:
        if not f.exists() or (want and want != name):
            continue
        ok, n = audit.verify(f)
        chains[name] = dict(ok=ok, rows=n if ok else None, broken_at=None if ok else n)
        for line in f.read_text().splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            rows.append(dict(project=name, **{k: r.get(k, "") for k in ("seq", "t", "kind", "actor", "action", "target", "result")}))
    text, since, until = (q.get("q") or "").lower(), q.get("since") or "", q.get("until") or ""
    keep = lambda r: ((not q.get("kind") or r["kind"] == q["kind"]) and (not q.get("actor") or q["actor"].lower() in r["actor"].lower()) and (not since or r["t"][:10] >= since)
                      and (not until or r["t"][:10] <= until) and (not text or text in " ".join(str(v) for v in r.values()).lower()))
    rows = sorted((r for r in rows if keep(r)), key=lambda r: (r["t"], r["project"], r["seq"] if isinstance(r["seq"], int) else 0), reverse=True)
    return dict(rows=rows[:limit], total=len(rows), shown=min(limit, len(rows)), chains=chains, kinds=sorted({r["kind"] for r in rows}))


def metrics_view(user_ok, days=7):
    """Metrics and alerts over the run records of every project the caller may see (`user_ok(pid)`)."""
    runs = []
    for f in sorted(PROJECTS.glob("*/project.json")):
        if user_ok(f.parent.name):
            runs += metrics.read_runs(f.parent / "runs.jsonl", f.parent.name)
    return metrics.compute(runs, days)


def audit_csv(rows):
    import csv
    import io
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["time", "project", "seq", "kind", "actor", "action", "target", "result"])
    for r in rows:
        # a cell that starts with = + - @ would run as a formula in a spreadsheet, so it is prefixed with an apostrophe
        w.writerow([("'" + str(c)) if str(c)[:1] and str(c)[0] in "=+-@" else c for c in (r["t"], r["project"], r["seq"], r["kind"], r["actor"], r["action"], r["target"], r["result"])])
    return out.getvalue()


def run_records(pid, limit=30):
    """One summary per recorded step run (runs.jsonl, written by core.traced), newest first: outcome, model calls and cost, repairs, whether the step's checks were met,
    and the approvals asked. This is a read-only view of what the agents recorded."""
    f, runs = pdir(pid) / "runs.jsonl", {}
    for line in (f.read_text().splitlines() if f.exists() else []):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        s = runs.setdefault(r.get("run"), dict(run=r.get("run"), agent=r.get("agent"), step=r.get("step"), t=r.get("t"), outcome="running or interrupted", calls=0, usd=0.0, secs=0.0,
                                               repairs=0, check_failures=0, retries=0, completion=None, approvals=0, refused=0, stops=[], prompt_version="", inputs=0, flagged=0))
        e = r.get("event")
        if e == "start":
            s.update(prompt_version=r.get("prompt_version", ""), inputs=len(r.get("inputs", [])), flagged=r.get("instruction_like_lines", 0))
        elif e == "tool_call":
            s["tools"] = s.get("tools", 0) + 1
            s["tool_errors"] = s.get("tool_errors", 0) + bool(r.get("error"))
        elif e == "subagent_end":
            s["subagents"] = s.get("subagents", 0) + 1
        elif e == "subagent_refused":
            s["stops"].append("subagent refused")
        elif e == "tool_denied":
            s["denied"] = s.get("denied", 0) + 1
        elif e == "model_call":
            s["calls"] += 1
            s["usd"] = round(s["usd"] + float(r.get("usd", 0)), 4)
        elif e == "repair":
            s["repairs"] += 1
        elif e == "check_failed":
            s["check_failures"] += 1
        elif e == "model_call_retry":
            s["retries"] += 1
        elif e in ("run_budget_stop", "run_calls_stop", "repair_refused"):
            s["stops"].append(e)
        elif e == "completion":
            s["completion"] = dict(met=r.get("met"), unmet=r.get("unmet", []), sections_missing=r.get("sections_missing", []))
        elif e == "approval_asked":
            s["approvals"] += bool(r.get("approved"))
            s["refused"] += not r.get("approved")
        elif e == "end":
            s.update(outcome=r.get("outcome", ""), secs=r.get("secs", 0))
    return sorted(runs.values(), key=lambda x: x.get("t") or "", reverse=True)[:limit]


def timing(pid):
    """How long each step has taken, from runs.jsonl. work = seconds the model was working (its calls); elapsed = start to end of each run, so it includes waiting for a person.
    A step sent back and run again adds its runs together. A run with no end that is not running now was interrupted: its work counts, its elapsed does not (unknown).
    An agent's elapsed is the union of its runs' time spans, so steps that ran side by side and overnight pauses are not double counted."""
    f, runs = pdir(pid) / "runs.jsonl", {}
    for line in (f.read_text().splitlines() if f.exists() else []):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        s = runs.setdefault(r.get("run"), dict(agent=r.get("agent"), step=r.get("step"), start=r.get("t"), end=None, secs=None, work=0.0, back=0))
        if r.get("event") == "model_call":
            s["work"] += float(r.get("secs", 0) or 0)
        elif r.get("event") == "end":
            s["end"], s["secs"] = r.get("t"), float(r.get("secs", 0) or 0)
        elif r.get("event") == "approval_asked" and not r.get("approved"):
            s["back"] += 1  # sent back (or blocked) inside this run
    live = {(q.agent, q.step): time.time() - q.started for q in MANAGER.active_runs(pid)}
    ordered = sorted((x for x in runs.values() if x["agent"] and x["step"] and x["start"]), key=lambda x: x["start"])
    running = {k: next((x for x in reversed(ordered) if (x["agent"], x["step"]) == k and x["end"] is None), None) for k in live}
    out, spans = {}, {}
    for x in ordered:
        k = (x["agent"], x["step"])
        a = out.setdefault(x["agent"], dict(work=0.0, elapsed=0.0, runs=0, interrupted=0, back=0, steps={}))
        st = a["steps"].setdefault(x["step"], dict(work=0.0, elapsed=0.0, runs=0, interrupted=0, back=0, live=None))
        is_live = running.get(k) is x
        secs = x["secs"] if x["end"] else (live[k] if is_live else None)
        for row in (a, st):
            row["runs"] += 1
            row["work"] += x["work"]
            row["elapsed"] += secs or 0.0
            row["interrupted"] += secs is None
            row["back"] += x["back"]
        if is_live:
            st["live"] = round(live[k])
        try:
            t0 = datetime.fromisoformat(x["start"])
            spans.setdefault(x["agent"], []).append((t0, t0 + timedelta(seconds=secs)) if secs is not None else None)
        except ValueError:
            pass
    for ag, sp in spans.items():  # union of the time spans, so parallel steps count once
        total, end = 0.0, None
        for a0, a1 in sorted(x for x in sp if x):
            if end is None or a0 > end:
                total, end = total + (a1 - a0).total_seconds(), a1
            elif a1 > end:
                total, end = total + (a1 - end).total_seconds(), a1
        out[ag]["elapsed"] = total
    for a in out.values():
        for row in (a, *a["steps"].values()):
            row["work"], row["elapsed"] = round(row["work"]), round(row["elapsed"])
    return out


def usage(pid):
    """Model use recorded by core.ask in the project's usage.jsonl, per agent and step, so a person sees what each agent's work cost. Input tokens include cache reads and writes."""
    f = pdir(pid) / "usage.jsonl"
    new = lambda: dict(calls=0, tokens_in=0, tokens_out=0, usd=0.0, secs=0.0)
    by = {}
    for line in (f.read_text().splitlines() if f.exists() else []):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        a = by.setdefault(r.get("agent", "?"), dict(new(), steps={}))
        for row in (a, a["steps"].setdefault(r.get("step") or r.get("agent", "?"), new())):
            row["calls"] += 1
            row["tokens_in"] += int(r.get("input", 0)) + int(r.get("cache_write", 0)) + int(r.get("cache_read", 0))
            row["tokens_out"] += int(r.get("output", 0))
            row["usd"] = round(row["usd"] + float(r.get("usd", 0)), 4)
            row["secs"] = round(row["secs"] + float(r.get("secs", 0)), 1)
    total = {k: sum(a[k] for a in by.values()) for k in ("calls", "tokens_in", "tokens_out")} | {"usd": round(sum(a["usd"] for a in by.values()), 4)}
    return dict(agents=by, total=total)


def run_cost(pid):
    """What the current or last run has cost so far: usage now minus usage when it began. None before any run since the server started."""
    b = MANAGER.base.get(pid)
    if b is None:
        return None
    t = usage(pid)["total"]
    return {k: round(t[k] - b[k], 4) if k == "usd" else t[k] - b[k] for k in ("calls", "tokens_in", "tokens_out", "usd")}


BUDGET_WARN = 0.8  # share of the limit at which the page warns; at 100% no new step starts


def budget_state(pid, p=None):
    """The project's spend limit against what usage.jsonl says was spent. A running step is never cut off mid-call (the per-call cap in core.py bounds it),
    so the last step can overshoot the limit by at most what one call, or one parallel group of calls, costs. The CLI's USD figure is an estimate."""
    limit = (p or load(pid)).get("budget_usd")
    if not limit:
        return None
    spent = usage(pid)["total"]["usd"]
    return dict(limit=limit, spent=spent, level="stop" if spent >= limit else "warn" if spent >= BUDGET_WARN * limit else "ok")


def routed_findings(pid):
    """The Critical and High findings the review report routes to a person, each with its line from the report, for the decision form."""
    f = pdir(pid) / "review" / "briefs" / "review-report.md"
    if not f.exists():
        return []
    rep = f.read_text()
    sec = rep.split("## Routed for human disposition", 1)[-1].split("\n## ", 1)[0].splitlines()
    out = []
    for fid, sev in review_agent.routed(rep):
        key = fid.split(" ", 1)[1] if fid.startswith("Scanner ") else f"**{fid}**"
        out.append(dict(id=fid, severity=sev, text=next((ln[2:] for ln in sec if ln.startswith("- ") and key in ln), fid)[:300]))
    return out


def saved_dispositions(pid):
    f = pdir(pid) / "inputs" / "dispositions.json"
    try:
        return json.loads(f.read_text()) if f.exists() else []
    except ValueError:
        return []


def save_dispositions(pid, data):
    """The tech lead's decisions from the form, checked by the Review agent's own rules, saved as the file the disposition step reads. Findings left undecided are simply not listed."""
    sev = {x["id"]: x["severity"] for x in routed_findings(pid)}
    if not sev:
        raise ValueError("The review report routes no Critical or High finding, so there is nothing to decide.")
    keep, problems, used = [], [], {}
    texts = review_agent.routed_text((pdir(pid) / "review" / "briefs" / "review-report.md").read_text())
    for e in data.get("entries") or []:
        if not (e.get("decision") or "").strip():
            continue
        f = str(e.get("finding", ""))
        e = dict(finding=f, decision=e["decision"], reason=" ".join(str(e.get("reason", "")).split()), **({"expires": e["expires"]} if e.get("expires") else {}))
        if f not in sev:
            problems.append(f"{f}: not a routed finding")
        elif why := review_agent.check_entry(e, sev[f], texts.get(f, ""), used):
            problems.append(f"{f}: {why}")
        else:
            used[" ".join(e["reason"].lower().split())] = f
            keep.append(e)
    if problems:
        raise ValueError("; ".join(problems))
    (pdir(pid) / "inputs" / "dispositions.json").write_text(json.dumps(keep, indent=1))
    p = load(pid)
    p["docs"] = [x for x in p["docs"] if x["name"] != "dispositions.json"] + [dict(name="dispositions.json", kind="waiver")]
    save(pid, p)
    return dict(saved=len(keep), undecided=[f for f in sev if f not in {k["finding"] for k in keep}])


def sre_incidents(pid):
    root = pdir(pid) / "sre" / "incidents"
    return [json.loads((f).read_text()) | {"id": f.parent.name} for f in sorted(root.glob("INC-*/incident.json"))] if root.exists() else []


UPSTREAM_AGENTS = ("coder", "qa", "review", "release")


def upstream(pid, agent):
    """A hash of what this stage's approvals depend on: the Coder on the approved scope and design, QA and Review on the code and the ticket,
    Release on the code. When it differs from the hash recorded at an approval, that approval is out of date."""
    d, p = pdir(pid), load(pid)
    if agent == "coder":
        parts = [chain.file_sha(d / "triage" / "briefs" / "approved-scope.md"), chain.file_sha(d / "architect" / "briefs" / "solution-baseline.md")]
    elif agent in ("qa", "review"):
        parts = [chain.code_fingerprint(p.get("repo")), chain.file_sha(d / "inputs" / "ticket.md")]
    elif agent == "release":
        parts = [chain.code_fingerprint(p.get("repo"))]
    else:
        return ""
    return chain.sha("|".join(parts).encode()) if any(parts) else ""


def answer_rows(pid):
    f = pdir(pid) / "answers.log"
    rows = []
    for line in (f.read_text().splitlines() if f.exists() else []):
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
    return rows


def steps_status(pid, agent):
    mod, out = MODS[agent], []
    now = upstream(pid, agent) if agent in UPSTREAM_AGENTS else ""
    rows = answer_rows(pid) if now else []
    for name, stage in stage_table(pid, agent).items():
        _, file, reviewers, prior = stage["entry"]
        roles = reviewers if isinstance(reviewers, list) else [reviewers]
        briefs = briefs_of(pid, agent, name)
        if briefs is None:
            out.append(dict(name=name, label=LABELS[agent][name], file=file, status="todo", text="Open an incident first", ready=False, produced=False,
                            roles=[dict(role=r, approved=False) for r in roles], skippable=False, suggest="", optional=name in getattr(mod, "OPTIONAL", ())))
            continue
        code, text = classify(baseline.problems(briefs, {m: mod.STEPS[m] for m in stage["members"]}))
        ready = not baseline.problems(briefs, {s: v for s, v in mod.STEPS.items() if v[1] in prior})
        sha = baseline.latest(briefs).get(file, {}).get("sha256")
        signed = baseline.signed_roles(briefs, file, sha) if sha and (briefs / file).exists() and baseline.sha256(briefs / file) == sha else []
        sk = baseline.skipped(briefs, file) if code == "approved" else None
        if sk:
            code, text = "skipped", f"Skipped by {sk['reviewer'][len('SKIPPED by '):]}: {sk['reason']}"
        if now and code == "approved":
            was = next((r.get("upstream") for r in reversed(rows) if r.get("agent") == agent and r.get("step") == name and r.get("answer") == "y"), "")
            if was and was != now:
                code, text = "stale", "Out of date: the approved scope, design or code changed after this was approved. Run it again."
        skippable = name in skipplan.SKIPPABLE.get(agent, []) and code in ("todo", "draft", "partial", "edited", "stale")
        out.append(dict(name=name, label=LABELS[agent][name], file=file, status=code, text=text, ready=ready, produced=(briefs / file).exists(),
                        roles=[dict(role=r, approved=r in signed) for r in roles], skippable=skippable, optional=name in getattr(mod, "OPTIONAL", ()),
                        suggest=suggestion(pid, agent, name) if skippable and ready and code == "todo" else ""))
    return out


def record_answer(pid, run, role, answer, source, approver=""):
    """Append-only record of who answered each prompt: source is "page" (a click on the page) or "operator" (a driver script with the operator token)."""
    row = dict(t=time.strftime("%Y-%m-%dT%H:%M:%S"), agent=run.agent, step=run.step, role=role, answer=answer, source=source, upstream=upstream(pid, run.agent),
               **({"approver": " ".join(approver.split())[:60]} if approver.strip() and source != "operator" else {}))
    with open(pdir(pid) / "answers.log", "a") as f:
        f.write(json.dumps(row) + "\n")
    audit.log("answer", source, "approve" if answer == "y" else "send back", f"{run.agent}:{run.step}", role, where=pdir(pid) / "audit.jsonl", approver=approver if source != "operator" else "operator")


EVIDENCE = [("scope", "triage", "approved-scope.md"), ("design", "architect", "solution-baseline.md"), ("qa", "qa", "qa-recommendation.md"),
            ("review", "review", "disposition-record.md"), ("release", "release", "deployment-log.md")]


def evidence(pid):
    """What the approvals of this project cover: each stage's closing document with its hash and approvers, the code fingerprint, the waivers in force,
    and any step that is stale because scope, design or code changed after it was approved."""
    p, d = load(pid), pdir(pid)
    items = []
    for what, agent, file in EVIDENCE:
        b = d / agent / "briefs"
        sha = chain.file_sha(b / file)
        rec = baseline.latest(b).get(file)
        items.append(dict(covers=what, file=f"{agent}/briefs/{file}", sha256=sha, approved_by=baseline.signed_roles(b, file, sha) if sha and rec else [],
                          approved_current=bool(rec and rec["sha256"] == sha)))
    repo = p.get("repo")
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip() if repo else ""
    stale = [f"{a}:{s['name']}" for a in UPSTREAM_AGENTS if a in MODS for s in steps_status(pid, a) if s["status"] == "stale"]
    return dict(project=pid, generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), items=items,
                code=dict(repo=repo, head=head, fingerprint=chain.code_fingerprint(repo)), stale_steps=stale,
                waivers=review_agent.waiver_status(d / "review" / "briefs"))


MAX_REWORK_ROUNDS = 3  # after this many send-backs a person decides: change the scope, waive, or stop


def rework_items(pid):
    """What is still open after QA and Review: defects whose status is not fixed, closed or waived, and Critical or High findings nobody has decided yet."""
    d, items = pdir(pid), []
    qa = d / "qa" / "briefs" / "defect-report.md"
    for line in (qa.read_text().splitlines() if qa.exists() else []):
        c = [x.strip() for x in line.strip().strip("|").split("|")]
        if len(c) >= 4 and re.fullmatch(r"DEF\d+", c[0]) and not re.search(r"(?i)fixed and retested|closed|withdrawn|rejected|waived", c[-1]):
            items.append(dict(source="QA defect report", id=c[0], severity=c[2].split(".")[0][:40], text=c[1][:200], evidence="qa/briefs/defect-report.md"))
    decided = {x.get("finding") for x in saved_dispositions(pid)}
    items += [dict(source="Review report", id=f["id"], severity=f["severity"], text=f["text"][:300], evidence="review/briefs/review-report.md")
              for f in routed_findings(pid) if f["id"] not in decided]
    return items


def rework(pid, source):
    """Write the open findings as the Coder's rework input, each with the file (and its hash) it came from, and record the send-back. Code only, no model."""
    items = rework_items(pid)
    if not items:
        raise ValueError("Nothing to send back: QA has no open defect and Review has no undecided Critical or High finding.")
    d = pdir(pid)
    f = d / "inputs" / "rework.md"
    prev = re.search(r"(?m)^Round: (\d+)", f.read_text()) if f.exists() else None
    n = int(prev.group(1)) + 1 if prev else 1
    if n > MAX_REWORK_ROUNDS:
        raise ValueError(f"These findings have been sent back {MAX_REWORK_ROUNDS} times and are still open. A person must decide: change the scope, waive them, or stop.")
    rows = "\n".join(f"| {i['id']} | {i['source']} | {i['severity']} | {i['text'].replace('|', '/')} | `{i['evidence']}` sha256 {chain.file_sha(d / i['evidence'])[:12]} |" for i in items)
    f.write_text(f"# Rework for the Coder\n\nRound: {n} of {MAX_REWORK_ROUNDS}\n\nWritten by code from the QA defect report and the Review report. Address each item or say why not; "
                f"the next QA and Review round starts from the new code.\n\n| ID | Source | Severity | Finding | Evidence |\n|---|---|---|---|---|\n{rows}\n")
    audit.log("decision", source, "send back to coding", f"rework round {n}", f"{len(items)} item(s)", where=d / "audit.jsonl")
    return dict(round=n, items=len(items), file="inputs/rework.md")


def inbox():
    """Every decision waiting on a person, across all projects, from the ledger (same check as the stage pages) and from runs stopped at a prompt.
    ponytail: Review dispositions and the coder hand-off decision are not listed yet; they are still decided on their own pages."""
    out = []
    for f in sorted(PROJECTS.glob("*/project.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        p = json.loads(f.read_text())
        skip = skipped(p, run=False)
        mine = []
        for agent, *_ in PIPELINE:
            if agent in MODS and agent not in skip:
                for s in steps_status(p["id"], agent):
                    if s["status"] in ("draft", "partial"):
                        mine.append(dict(project=p["id"], name=p["name"], agent=agent, step=s["name"], kind="approve", what=f"{s['label']}: {s['file']}",
                                         roles=[x["role"] for x in s["roles"] if not x["approved"]]))
        listed = {(x["agent"], x["step"]) for x in mine}
        for r in MANAGER.of(p["id"]):  # a run waiting at its prompt for a step already listed above is the same decision
            if r.state == "awaiting" and r.pending and (r.agent, r.step) not in listed:
                out.append(dict(project=p["id"], name=p["name"], agent=r.agent, step=r.step, kind="answer", what="A running step is waiting for an answer", roles=[r.pending["role"]]))
        out += mine
    return out


def release_preview(pid):
    """What a promotion would do right now, without doing it: the release agent's dry run (the same refusal checks, the exact commands, the warnings; no authorization asked, no command run
    and nothing recorded). Read-only checks the plan itself contains, such as the AWS account check, do run."""
    p = load(pid)
    if not p["repo"]:
        raise ValueError("Set the repository folder first (under 'Coder setup'): the release commands run there.")
    r = subprocess.run([sys.executable, str(ROOT / "agents" / "release" / "agent.py"), "promote", "--dry-run", "--repo", p["repo"]], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120,
                       env=dict(os.environ, SDLC_WORKSPACE=str(pdir(pid))), cwd=str(pdir(pid)))
    return dict(ok=r.returncode == 0, text=((r.stdout or "") + (r.stderr or "")).strip()[-6000:])


def project_rows():
    """One row per project for the overview: progress, where each stage stands (done, needs a person, running, todo, not required), the current step and who it
    waits on, spend against the budget, and whether every required stage is approved. Reads the same ledgers as the stage pages."""
    rows = []
    for f in sorted(PROJECTS.glob("*/project.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        p = json.loads(f.read_text())
        pid, kind = p["id"], p.get("kind", "existing")
        skip = skipped(p)
        runs = MANAGER.of(pid)
        stages, done, total, current, waiting, nstop = [], 0, 0, "", 0, 0
        for agent, name, *_ in PIPELINE:
            short = name.replace(" Agent", "")
            if agent not in MODS or agent in skip:
                stages.append(dict(agent=agent, name=short, state="notreq"))
                continue
            st = counted(steps_status(pid, agent))
            n_ok = sum(s["status"] in ("approved", "skipped") for s in st)
            if agent == "triage" and n_ok == 0 and not any(x["kind"] == "issues" for x in p["docs"]):
                stages.append(dict(agent=agent, name=short, state="notreq"))
                continue
            done, total = done + n_ok, total + len(st)
            ask = [s for s in st if s["status"] in ("draft", "partial")]
            live = [r for r in runs if r.agent == agent and r.state in ("running", "awaiting")]
            pend = [r for r in live if r.state == "awaiting" and r.pending]
            state = "done" if n_ok == len(st) else "needs" if ask or pend else "running" if live else "todo"
            stages.append(dict(agent=agent, name=short, state=state))
            waiting += len({s["name"] for s in ask} | {r.step for r in pend})  # one step is one decision, even when a run waits at its prompt too
            if state != "done" and not current:
                nxt = next((s for s in st if s["status"] not in ("approved", "skipped")), None)
                label = nxt["label"] if nxt else ""
                if ask:
                    roles = [x["role"].split(" (")[0] for s in ask[:1] for x in s["roles"] if not x["approved"]]
                    current = f"{short} · {ask[0]['label']}: waiting for {', '.join(roles) or 'a person'}"
                elif pend:
                    current = f"{short} · {pend[0].step}: waiting for {pend[0].pending['role'].split(' (')[0]}"
                elif live:
                    current = f"{short} · {live[0].step}: running"
                else:
                    current = f"{short} · next: {label}"
        rel = next((s for s in stages if s["agent"] == "release"), None)
        released = bool(rel and rel["state"] == "done")
        completed = bool(total and done == total)
        b = budget_state(pid, p)
        rows.append(dict(id=pid, name=p["name"], created=p["created"], kind=kind, hidden=bool(p.get("hidden")), not_needed=p.get("not_needed", []), done=done, total=total, stages=stages, current=current or ("All stages approved" if completed else ""),
                         waiting=waiting, usd=usage(pid)["total"]["usd"], budget=(b or {}).get("limit"), released=released, completed=completed,
                         skipped_stages=[g[1].replace(" Agent", "") for g in PIPELINE if g[0] in skip],
                         updated=datetime.fromtimestamp(f.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")))
    return rows


_SUG = {}  # (pid, agent, step) -> (time, reason): the rules read files and scan a repository, so do not repeat that on every poll


def context(pid, agent):
    p, d = load(pid), pdir(pid)
    rd = lambda f: (f.read_text() if f.exists() else "")
    ctx = dict(src="\n".join(rd(d / "inputs" / x["name"]) for x in p["docs"] if x["kind"] == "source"),
               meetings=sum(x["kind"] == "meeting" for x in p["docs"]))
    if agent == "coder" and p["repo"] and pathlib.Path(p["repo"]).is_dir():
        pl = adapters.plan(p["repo"])
        ctx.update(stacks=[x["name"] for x in pl["stacks"]], gaps=pl["gaps"], unsupported=pl["unsupported"])
    if agent == "review" and p["repo"] and pathlib.Path(p["repo"]).is_dir():
        from agents.coder import diffscan
        diff = review_agent.change_diff(p["repo"])
        files = review_agent.changed_files(diff)
        src = [f for f in files if not qa_agent.C.is_test_path(f)]
        ctx.update(diff=diff, ui=any(review_agent.UI_FILES.search(f) for f in files), interface=any(diffscan.is_interface(f) or f.rsplit("/", 1)[-1] in
                   ("package.json", "requirements.txt", "pyproject.toml", "go.mod", "pom.xml") for f in files), all_new=bool(src) and all(review_agent.is_new_file(diff, f) for f in src),
                   costly=any(re.search(r"(?i)(dockerfile|\.tf$|terraform|cloudformation|serverless|\.ya?ml$|requirements|package\.json|pom\.xml|go\.mod|pyproject)", f) for f in files),
                   compliance=bool(re.search(r"(?i)gdpr|hipaa|pci|soc ?2|iso ?27001|compliance|retention|audit", ctx["src"] + rd(d / "inputs" / "ticket.md"))))
    if agent == "qa":
        qb = d / "qa" / "briefs"
        ctx["scope"] = rd(qb / "test-scope.md") + rd(qb / "risk-plan.md") if (qb / "test-scope.md").exists() else None
        ctx["high"] = bool(re.search(r"\bHigh\b", rd(qb / "risk-plan.md")))
        if p["repo"] and pathlib.Path(p["repo"]).is_dir():
            r = p["repo"]
            files = set(qa_agent.C.git(r, "diff", "--name-only", "HEAD")[1].splitlines()) | qa_agent.C.untracked(r)
            lines = sum(len((pathlib.Path(r) / f).read_text(errors="ignore").splitlines()) for f in files if (pathlib.Path(r) / f).is_file())
            ctx["changed"] = (len(files), lines)
    return ctx


def suggestion(pid, agent, step):
    key, now = (pid, agent, step), time.time()
    if key in _SUG and now - _SUG[key][0] < 20:
        return _SUG[key][1]
    try:
        reason = skipplan.suggest(agent, step, context(pid, agent))
    except Exception:  # a suggestion must never break the page
        reason = ""
    _SUG[key] = (now, reason)
    return reason


def skip(pid, data):
    """A person confirms that a step is not needed. Code writes the placeholder and pins it in the ledger; no model runs."""
    agent, step = data.get("agent"), data.get("step")
    name, reason = (data.get("name") or "").strip(), (data.get("reason") or "").strip()
    if step not in skipplan.SKIPPABLE.get(agent, []):
        raise ValueError("This step cannot be skipped.")
    if len(name) < 2 or len(reason) < 8:
        raise ValueError("Give your name and a reason (a sentence) for skipping this step.")
    if MANAGER.active(pid):
        raise ValueError("A step is running for this project. Answer it or stop it first.")
    st = next(x for x in steps_status(pid, agent) if x["name"] == step)
    if not st["ready"]:
        raise ValueError("An earlier step must be approved first.")
    mod, briefs = MODS[agent], pdir(pid) / agent / "briefs"
    out = briefs / stage_table(pid, agent)[step]["entry"][1]
    briefs.mkdir(parents=True, exist_ok=True)
    if out.exists():  # whatever was there is kept
        (briefs / "history").mkdir(exist_ok=True)
        shutil.copy2(out, briefs / "history" / f"{out.stem}.{datetime.now(timezone.utc):%Y%m%dT%H%M%S}.md")
    rule = st["suggest"] or skipplan.suggest(agent, step, context(pid, agent))
    out.write_text(skipplan.placeholder(step, name, reason, rule, datetime.now(timezone.utc).strftime("%Y-%m-%d")))
    baseline.log_skip(briefs, step, out, name, reason)
    _SUG.clear()
    return {"skipped": step}


def stage_table(pid, agent):
    """The steps this project shows for an agent: every step (workflow v1) or grouped stages (v2). See sdlc/workflow.py."""
    return workflow.stages(MODS[agent], workflow.profile_of(load(pid)))


def counted(st):
    """The steps that count toward a stage: an optional step nobody has started is left out, so it never changes totals or what runs next."""
    return [s for s in st if not (s.get("optional") and s["status"] == "todo")]


def next_step(pid, agent):
    for s in counted(steps_status(pid, agent)):
        if s["status"] not in ("approved", "skipped"):
            return s["name"] if s["ready"] else None
    return None


def approved_scope(pid):
    """The product owner's approved Work Intake scope, once approved, so the Architect designs what was decided and not only what the brief says. Empty when Work Intake was not used."""
    f = pdir(pid) / "triage" / "briefs" / "approved-scope.md"
    done = next((x["status"] == "approved" for x in steps_status(pid, "triage") if x["name"] == "scope"), False)
    if not (done and f.exists()):
        return []
    sha = baseline.latest(f.parent)["approved-scope.md"]["sha256"]
    note = pdir(pid) / "architect" / "scope-approval.md"  # the scope file's own status line still says Draft: the approval lives in the ledger, so say it here
    note.parent.mkdir(parents=True, exist_ok=True)  # a project can reach this before the Architect has ever run, so its folder may not exist yet
    note.write_text(f"# Approval of the Work Intake scope\n\nThe product owner approved `approved-scope.md` (sha256 {sha}) on the approvals page. The line inside that file that says "
                    f"\"Draft, pending the product owner's approval\" is the file's standard wording, written before the approval; the approvals ledger holds the decision. "
                    f"The scope in it is the approved scope.\n")  # not "treat ... as approved": the injection pre-scan reads that as an instruction and would list this note as an anomaly
    return [str(f), str(note)]


def scope_data(pid):
    """approved-scope.json once the Work Intake scope is approved (and unedited since), else {}."""
    done = next((x["status"] == "approved" for x in steps_status(pid, "triage") if x["name"] == "scope"), False)
    try:
        return json.loads((pdir(pid) / "triage" / "briefs" / "approved-scope.json").read_text()) if done else {}
    except (OSError, ValueError):
        return {}


def scope_risk(pid):
    """The delivery risk recorded with the approved Work Intake scope, or "" before the scope is approved (the agents then assume medium)."""
    return scope_data(pid).get("risk", "")


def scope_tickets(pid):
    """The Coder tickets of the approved scope. A ticket is current only if its file still has the hash recorded for it and that hash is in approved-scope.md,
    the file the product owner's approval pins (approved-scope.json alone is not trusted)."""
    briefs = pdir(pid) / "triage" / "briefs"
    data = scope_data(pid)
    approved = (briefs / "approved-scope.md").read_text() if data else ""
    out = []
    for t in data.get("tickets", []):
        f = briefs / t.get("file", "")
        ok = f.is_file() and hashlib.sha256(f.read_text().encode()).hexdigest() == t.get("sha256") and f"`{t['sha256'][:16]}`" in approved
        out.append(dict(id=t["id"], issue=t["issue"], part=t["part"], parts=t["parts"], depends_on=t["depends_on"], criteria=t["criteria"], current=ok))
    return out


def use_scope_ticket(pid, p, tid):
    """Make one ticket of the approved scope the Coder's ticket (inputs/ticket.md)."""
    t = next((x for x in scope_tickets(pid) if x["id"] == tid), None)
    if not t:
        raise ValueError(f"{tid} is not a ticket of the approved Work Intake scope.")
    if not t["current"]:
        raise ValueError(f"{tid} was changed after the scope was approved. Run the Work Intake scope step again and approve it.")
    text = (pdir(pid) / "triage" / "briefs" / "tickets" / f"{tid}.md").read_text()
    (pdir(pid) / "inputs").mkdir(exist_ok=True)
    (pdir(pid) / "inputs" / "ticket.md").write_text(text)
    audit.log("ticket", "page", "use", tid, "from the approved Work Intake scope", where=pdir(pid) / "audit.jsonl")
    p["ticket"], p["ticket_id"] = True, tid


def baseline_approval(pid):
    """What the approvals ledger says about the Architect's solution baseline, written as a note the next agents can read. The baseline file's own status line says Draft (a model
    never writes Approved), so an agent that only reads files cannot see that three reviewers approved it. Empty until the handoff step is approved."""
    briefs, handoff_ok = pdir(pid) / "architect" / "briefs", next((x["status"] == "approved" for x in steps_status(pid, "architect") if x["name"] == "handoff"), False)
    f, log = briefs / "solution-baseline.md", briefs / "approvals.log"
    if not (handoff_ok and f.exists() and log.exists()):
        return []
    sha = baseline.sha256(f)
    recs = [r for r in (json.loads(x) for x in log.read_text().splitlines() if x.strip()) if r.get("file") == f.name and r.get("sha256") == sha]
    if not recs:  # edited since it was approved: the ledger approved different content
        return []
    who = "\n".join(f"- {r['reviewer'].split(' (')[0]}" + (f", answered by {r['actor']}" if r.get("actor") else "") for r in recs)
    note = pdir(pid) / "architect" / "baseline-approval.md"
    note.write_text(f"# Approval of the solution baseline\n\n`solution-baseline.md` (sha256 {sha}) was approved on the approvals page by:\n\n{who}\n\n"
                    f"The status line inside that file says \"Draft, pending approval\". That is the file's standard wording, written before the approval; the approvals ledger holds the decision.\n")
    return [str(note)]


def step_args(p, agent, step):
    step = next((m[0] for n, m in getattr(MODS[agent], "MERGES", {}).items() if n == step), step)  # a stage takes the arguments of its first step
    d = pdir(p["id"]) / "inputs"
    src = [str(d / x["name"]) for x in p["docs"] if x["kind"] == "source"]
    notes = [str(d / x["name"]) for x in p["docs"] if x["kind"] == "meeting"]
    if agent == "architect":
        if step in SOURCE_STEPS:
            return src + approved_scope(p["id"])
        if step == "record":
            if not notes:
                raise ValueError("Add the client meeting notes first (use 'Add meeting notes'). If there was no meeting, add a note that says so.")
            return notes
        return src + notes + approved_scope(p["id"]) if step == "handoff" else []
    if agent == "triage":
        if step in ("import", "intake"):
            files = [str(d / x["name"]) for x in p["docs"] if x["kind"] == "issues"]
            review = pdir(p["id"]) / "sre" / "incidents" / (p.get("incident") or "-") / "briefs" / "incident-review.md"
            if not files and not review.exists():
                raise ValueError("Add the issues first (under Documents, add a csv, json or markdown file as 'Issues').")
            return files + (["--sre-review", str(review)] if review.exists() else [])
        return []
    if agent == "sre":
        args = sre_args(p, d, step)
        if step not in sre_agent.SERVICE_STEPS:
            if not p.get("incident"):
                raise ValueError("Open an incident first (the SRE card has an Open incident button).")
            args += ["--incident", p["incident"]]
        return args
    return step_args_rest(p, agent, step, d, src, notes)


def sre_args(p, d, step):
    of = lambda kind: [str(d / x["name"]) for x in p["docs"] if x["kind"] == kind]
    if step == "context":
        if not of("sre"):
            raise ValueError("Add the service catalog entry first (under Documents, add it as 'SRE service document'; add runbooks, SLOs and alert rules the same way).")
        return of("sre")
    if step in ("health", "recovery"):
        ev = of("evidence" if step == "health" else "recovery")
        if not any(f.endswith(".csv") for f in ev):
            raise ValueError("Add a metrics snapshot first (a .csv with time,metric,value) as " + ("'SRE evidence'." if step == "health" else "'SRE recovery evidence' (a newer snapshot taken after the action)."))
        return [a for f in ev for a in ((("--metrics" if f.endswith(".csv") else "--events" if f.endswith(".jsonl") else "--logs"), f))]
    if step == "triage":
        if not of("incident"):
            raise ValueError("Add the incident note first (under Documents, add it as 'SRE incident note').")
        return of("incident")
    if step == "remediate":
        acts = [a for a in p.get("actions", []) if a]
        pol, al = of("policy"), of("allowlist")
        if not acts:
            return []  # read-only: nothing is requested, so nothing is changed
        if not (pol and al and p["repo"]):
            raise ValueError("To authorize an action, add a policy and an allowlist (as 'SRE policy' and 'SRE allowlist') and set the repository folder: the action's command runs there.")
        return ["--policy", pol[0], "--allowlist", al[0], "--repo", p["repo"], *[a for x in acts for a in ("--action", x)]]
    return []


def step_args_rest(p, agent, step, d, src, notes):
    if agent == "release":
        if step in ("request",):
            asks = [str(d / x["name"]) for x in p["docs"] if x["kind"] == "release"]
            if not asks:
                raise ValueError("Add the release request first (under Documents, add it as 'Release request').")
            more = [str(pdir(p["id"]) / a / "briefs" / f) for a, f in (("coder", "pull-request.md"), ("qa", "qa-recommendation.md"), ("review", "review-report.md")) if (pdir(p["id"]) / a / "briefs" / f).exists()]
            return asks + more
        if step in ("provenance", "config", "promote", "monitor", "rollback"):
            if not p["repo"]:
                raise ValueError("Set the repository folder first (under 'Coder setup'): the release commands run there.")
            return ["--repo", p["repo"]]
        aws = [str(d / x["name"]) for x in p["docs"] if x["kind"] in ("aws", "profile")]
        extra = ["--profile", aws[-1]] if step == "plan" and aws else []  # a deployment profile (local Docker or AWS Lambda): the deploy, health and rollback commands are generated from it
        return (["--repo", p["repo"]] if p["repo"] and step in ("readiness", "plan") else []) + extra  # the repository is evidence for which release targets apply
    if agent == "review" and step == "disposition":
        w = [str(d / x["name"]) for x in p["docs"] if x["kind"] == "waiver"]
        rep = pdir(p["id"]) / "review" / "briefs" / "review-report.md"
        if not w and rep.exists() and not review_agent.routed(rep.read_text()):
            return []  # nothing is routed for a decision, so there is nothing to disposition
        if not w:
            raise ValueError("Add the tech lead's decisions first (under Documents, add a JSON file as 'Dispositions and waivers'). It is a list of {finding, decision (fix, waive or defer), reason, expires}.")
        return ["--dispositions", w[-1]]
    if agent in ("qa", "review") and step in ("recommend", "report"):
        return []
    if not p["repo"]:
        raise ValueError("Set the repository the coder should work in (under 'Coder setup').")
    repo = ["--repo", p["repo"]]
    if agent == "review":
        if step != "context":
            return repo
        if not p["ticket"]:
            raise ValueError("Paste the approved ticket first (under 'Coder setup').")
        cb, ab = pdir(p["id"]) / "coder" / "briefs", pdir(p["id"]) / "architect" / "briefs"  # the change's design and pull request, when they exist
        more = [str(b / f) for b, f in ((cb, "pull-request.md"), (cb, "change-plan.md"), (ab, "solution-baseline.md")) if (b / f).exists()]
        return [str(d / "ticket.md"), *more, *baseline_approval(p["id"]), *repo]
    if agent == "qa":
        if step == "scope":
            if not p["ticket"]:
                if _audit(p):  # no ticket: the approved use-case audit is the requirements, one UC per row
                    return [str(pdir(p["id"]) / "qa" / "briefs" / "use-case-audit.md"), *repo]
                raise ValueError("Paste the approved ticket first (under 'Coder setup'), or run and approve the QA use-case audit.")
            cb = pdir(p["id"]) / "coder" / "briefs"  # the change details the QA agent reviews, when the Coder has produced them
            return [str(d / "ticket.md"), *[str(cb / f) for f in ("pull-request.md", "change-plan.md") if (cb / f).exists()], *repo]
        return repo + ([a for c in p["checks"] for a in ("--check", c)] + (["--container"] if p.get("qa_container") else []) if step == "execute" else [])
    if step == "understand":
        if not p["ticket"]:
            raise ValueError("Paste the approved ticket first (under 'Coder setup').")
        # the ticket cites the architect's requirement IDs, so the approved-or-not baseline and requirements are supplied as design input
        arch = [str(pdir(p["id"]) / "architect" / "briefs" / f) for f in ("solution-baseline.md", "requirements.md", "human-approval.md")
                if (pdir(p["id"]) / "architect" / "briefs" / f).exists()]
        arch += baseline_approval(p["id"])
        arch += [str(pdir(p["id"]) / "inputs" / "rework.md")] if (pdir(p["id"]) / "inputs" / "rework.md").exists() else []
        return [str(d / "ticket.md"), *[x for x in src if not x.endswith("project-brief.md")], *arch, *repo]
    if step == "tests":
        return repo + [a for c in p["checks"] for a in ("--check", c)]
    if step == "handoff":
        return repo + ["--no-decision"]  # the decision is made by a person on the page, never by the process
    return repo


def build_cmd(agent, step, args):
    return [sys.executable, "-u", str(ROOT / "agents" / agent / "agent.py"), step, *args]


# ------------------------------------------------------------------------------------------------ runs

APPROVE = re.compile(r"\[([^\n]*)\] approve\? \[y/N\] $")


class Run:
    """One agent step running as a child process. It stops at each `approve? [y/N]` prompt until a person answers on the page."""

    def __init__(self, pid, agent, step, args, auto=False, recheck=None):
        self.pid, self.agent, self.step, self.auto, self.recheck = pid, agent, step, auto, recheck
        self.state, self.pending, self.log, self.rc, self.buf, self.lock = "running", None, [], None, "", None
        self.started = time.time()
        env = dict(os.environ, SDLC_WORKSPACE=str(pdir(pid)), PYTHONUNBUFFERED="1", SDLC_APPROVER_FILE=str(pdir(pid) / "approver.json"))
        if load(pid).get("auto_approve"):
            env["SDLC_AUTO_APPROVE"] = "local"
        if load(pid).get("approval_policy"):
            env["SDLC_APPROVAL_POLICY"] = str(APPROVAL_POLICY)
        if risk := scope_risk(pid):
            env["SDLC_RISK"] = risk
        self.proc = subprocess.Popen(build_cmd(agent, step, args), cwd=str(pdir(pid)), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, bufsize=0)
        threading.Thread(target=self._read, daemon=True).start()

    def _lines(self, text):
        for line in text.splitlines():
            if line.strip():
                self.log.append(line[:600])
        del self.log[:-400]

    def _read(self):
        fd = self.proc.stdout.fileno()
        while True:
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            with LOCK:
                self.buf += chunk.decode(errors="replace")
                *done, self.buf = self.buf.split("\n")
                self._lines("\n".join(done))
                if (m := APPROVE.search(self.buf)):
                    first = not self.pending or self.pending["role"] != m.group(1)
                    self.pending, self.state = dict(role=m.group(1)), "awaiting"
                    if first:
                        notify.waiting(self.pid, load(self.pid)["name"], self.agent, self.step, m.group(1))
                        if notify.auto_after_notice() and not m.group(1).startswith("BLOCKED") and (self.agent, self.step) not in NEVER_AUTO:
                            threading.Thread(target=self._auto, args=(m.group(1),), daemon=True).start()
        self.rc = self.proc.wait()
        with LOCK:
            self._lines(self.buf)
            self.buf, self.pending = "", None
            if self.state != "stopped":
                self.state = "done" if self.rc == 0 else "failed"
        MANAGER.finished(self)

    def _auto(self, role):
        """SDLC_AUTO_APPROVE=notify: the approver was told by email, and the run goes on as if approved. It is recorded as source "auto" with the name "auto: <role>", never as a person.
        A blocked draft, a production promotion and a remediation are never answered this way."""
        try:
            name = f"auto: {users.short(role)}"
            self.respond("y", "", "auto", name)
            record_answer(self.pid, self, role, "y", "auto", name)
        except ValueError:
            pass  # the prompt was answered or stopped meanwhile

    def respond(self, answer, feedback="", source="page", approver=""):
        with LOCK:
            if not self.pending:
                raise ValueError("Nothing is waiting for an answer.")
            if answer == "y" and self.pending["role"].startswith("BLOCKED"):
                raise ValueError("Approval is blocked: the step's checks are not met. Send it back with feedback saying what should change.")
            name = "operator" if source == "operator" else " ".join((approver or "").split())[:60] or "page"  # declared by the person, not proven; an operator driver is always "operator"
            (pdir(self.pid) / "approver.json").write_text(json.dumps(dict(name=name, source=source)))
            self.log.append(f"[{'operator' if source == 'operator' else 'auto' if source == 'auto' else 'you'}] {'approved' if answer == 'y' else 'sent back'}: {self.pending['role']}"
                            + (f" ({' '.join(feedback.split())[:200]})" if answer == "n" else ""))
            self.pending, self.buf, self.state = None, "", "running"
            self.proc.stdin.write((answer + "\n").encode())
            if answer == "n":
                self.proc.stdin.write((" ".join(feedback.split()) or "Please revise.").encode() + b"\n")
            self.proc.stdin.flush()

    def stop(self):
        with LOCK:
            self.state, self.pending = "stopped", None
        self.proc.terminate()

    def info(self):
        with LOCK:
            return dict(agent=self.agent, step=self.step, state=self.state, pending=self.pending, rc=self.rc, auto=self.auto, log=self.log[-80:])


# Steps of one agent that only read and draft from the same approved input, so they can run side by side.
# ponytail: Review's six checks (read-only tools, each needs only review-context.md); add a group here only after checking its steps' `prior` lists.
PARALLEL = {"review": ["correctness", "interfaces", "security", "reliability", "accessibility", "cost"]}


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True  # exists, not ours


def take_lock(pid, agent, step):
    """One lock file per project and step, shared by every server and tab on this machine. It names the process that holds it;
    a lock whose process has died (crash, kill) is stale and is taken over. Returns the path, or raises ValueError."""
    d = pdir(pid) / ".locks"
    d.mkdir(exist_ok=True)
    f = d / f"{agent}-{step}.lock"
    for _ in range(2):
        try:
            fd = os.open(f, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                owner = int(f.read_text().strip() or 0)
            except (OSError, ValueError):
                owner = 0
            if owner and owner != os.getpid() and _alive(owner):
                raise ValueError(f"That step is already running in another window or server (process {owner}).")
            f.unlink(missing_ok=True)  # stale: its process is gone (or it is ours and no run holds it)
            continue
        with os.fdopen(fd, "w") as h:
            h.write(str(os.getpid()))
        return f
    raise ValueError("Could not lock that step; try again.")


class Manager:
    def __init__(self):
        self.runs = {}  # project id -> the runs of the current batch (one, or several for a parallel group)
        self.everything = {}  # project id -> "" while Run everything is going, else why it stopped
        self.only = {}  # project id -> the agents chosen for this one run (Run this agent), over the stored choice
        self.base = {}  # project id -> the usage totals when the current run began, so the page can show what this run has cost (in memory: lost on a restart)

    def of(self, pid):
        return self.runs.get(pid, [])

    def active_runs(self, pid):
        return [r for r in self.of(pid) if r.state in ("running", "awaiting")]

    def active(self, pid):
        a = self.active_runs(pid)
        return a[0] if a else None

    def current(self, pid):
        """The run the page shows: one that needs an answer first, then any running one, then the latest."""
        rs = self.of(pid)
        return next((r for r in rs if r.state == "awaiting"), None) or self.active(pid) or (rs[-1] if rs else None)

    def start(self, pid, agent, step, auto=False, recheck=None):
        with LOCK:
            if agent not in MODS or step not in stage_table(pid, agent):
                raise ValueError("Unknown step.")
            if (b := budget_state(pid, load(pid))) and b["level"] == "stop":
                raise ValueError(f"The project budget of ${b['limit']:.2f} is used up (${b['spent']:.2f} spent). Raise the limit in the project settings to continue.")
            group = PARALLEL.get(agent, [])
            busy = self.active_runs(pid)
            if busy and not (step in group and all(r.agent == agent and r.step in group for r in busy)):
                raise ValueError("A step is already running for this project. Answer it or stop it first.")
            if any(r.agent == agent and r.step == step for r in busy):
                raise ValueError("That step is already running.")
            s = next(x for x in steps_status(pid, agent) if x["name"] == step)
            if not s["ready"]:
                raise ValueError("An earlier step must be approved first.")
            if not busy:
                self.runs[pid] = []
            lock = take_lock(pid, agent, step)
            try:
                first = Run(pid, agent, step, step_args(load(pid), agent, step), auto, recheck)
            except BaseException:
                lock.unlink(missing_ok=True)
                raise
            first.lock = lock
            self.runs[pid].append(first)
            if auto and recheck is None and step in group:  # "Run all": the other ready steps of the group start with it
                for x in steps_status(pid, agent):
                    if x["name"] in group and x["name"] != step and x["ready"] and x["status"] not in ("approved", "skipped") \
                            and not x["suggest"] and not any(r.step == x["name"] for r in self.runs[pid]):
                        try:
                            lk = take_lock(pid, agent, x["name"])
                        except ValueError:
                            continue  # another window has that sibling; leave it to them
                        r = Run(pid, agent, x["name"], step_args(load(pid), agent, x["name"]), auto, None)
                        r.lock = lk
                        self.runs[pid].append(r)
            return first

    ORDER = ("triage", "architect", "coder", "qa", "review", "release")  # SRE needs an incident and evidence, so a person starts it

    def advance(self, pid):
        """Run everything: start the next stage that is not finished. Returns "" if a step was started, else why it stopped. Never starts a promotion."""
        p = load(pid)
        sel = self.only.get(pid) if self.only.get(pid) is not None else p.get("run_agents")
        if sel is not None and not set(sel) & set(self.ORDER):
            return "SRE is started from its own card: it needs a service record, evidence and an incident."
        for agent in self.ORDER:
            if agent in skipped(p, only=sel):
                continue
            st = steps_status(pid, agent)
            if all(s["status"] in ("approved", "skipped") for s in counted(st)):
                continue
            if agent == "triage" and sel is None and not any(x["kind"] == "issues" for x in p["docs"]):
                continue  # a full run with no issues added: nothing to sort
            step = next_step(pid, agent)
            name = dict((x[0], x[1]) for x in PIPELINE)[agent]
            if not step:
                return f"{name}: the next step is waiting on an earlier one or on a person. Open it to see what is needed."
            if (agent, step) in NEVER_AUTO:
                return f"Stopped before {step}: a promotion is never started automatically. Open the Release agent, check the commands and start it yourself."
            if agent == "coder" and p.get("auto_approve") and not p.get("ticket"):
                try:
                    p["ticket"] = draft_ticket(pid, p, "auto:local")
                    save(pid, p)
                    audit.log("auto_ticket", "auto:local", "create", "coder ticket", "from approved Architect baseline", where=pdir(pid) / "audit.jsonl")
                except ValueError as e:
                    return f"Coder ticket could not be generated: {e}"
            if not p.get("auto_approve") and (why := next(x["suggest"] for x in st if x["name"] == step)):
                return f"Paused before {name} step {step}: it may not be needed ({why}) Skip it or run it from the page."
            try:
                self.start(pid, agent, step, auto=True)
            except ValueError as e:
                return f"{name}: {e}"
            return ""
        return "Everything chosen for this run is approved." if sel is not None else "Everything up to promotion is approved."

    def run_everything(self, pid, agents=None):
        """Start a run: the full run, the agents chosen for the project, or `agents` for this one run. Refused with every missing input listed at once."""
        p = load(pid)
        if agents is not None and (not isinstance(agents, list) or not agents or [x for x in agents if x not in AGENT_ORDER]):
            raise ValueError("Choose at least one agent from: " + ", ".join(AGENT_ORDER) + ".")
        if self.active_runs(pid):
            raise ValueError("A step is already running for this project. Answer it or stop it first.")
        need = inputs_for(p, agents if agents is not None else p.get("run_agents"))
        if need["blocking"]:
            raise ValueError("This run cannot start yet. Missing: " + "; ".join(need["blocking"]) + ". Add them under Inputs for this run.")
        self.only[pid] = agents
        self.base[pid] = usage(pid)["total"]
        self.everything[pid] = ""
        self.everything[pid] = self.advance(pid)

    def finished(self, run):
        if getattr(run, "lock", None):
            run.lock.unlink(missing_ok=True)
        if run.pid in self.everything and run.state in ("failed", "stopped"):
            self.everything[run.pid] = f"Stopped: {run.agent} {run.step} {run.state}."
        if not (run.auto and run.state == "done"):
            return
        if run.agent == "coder" and run.step == "handoff" and load(run.pid).get("auto_approve"):
            try:
                cb = pdir(run.pid) / "coder" / "briefs"
                issues = handoff.issues((cb / "review-report.md").read_text(), (cb / "test-report.md").read_text(), (cb / "pull-request.md").read_text())
                if handoff.needs_reason(issues):
                    self.everything[run.pid] = "Stopped at Coder handoff: open or unverified items need a decision."
                    return
                handoff_decision(run.pid, dict(decision="approve", name="auto:local", reason=""))
            except (OSError, ValueError) as e:
                self.everything[run.pid] = f"Stopped at Coder handoff: {e}"
                return
        if any(r is not run and (r.state in ("running", "awaiting") or r.state in ("failed", "stopped")) for r in self.of(run.pid)):
            return  # a parallel sibling is still running or did not finish: carry on only when all of them are done
        if isinstance(run.recheck, list):  # re-check: only the steps the person picked, in order
            step = run.recheck[0] if run.recheck else None
        else:
            step = next_step(run.pid, run.agent)
        if not step:
            if run.pid in self.everything:  # the stage is finished: carry on with the next one
                self.everything[run.pid] = self.advance(run.pid)
            return
        if (run.agent, step) in NEVER_AUTO:
            if run.pid in self.everything:
                self.everything[run.pid] = f"Stopped before {step}: a promotion is never started automatically. Open the Release agent, check the commands and start it yourself."
            with LOCK:
                run.log.append(f"[auto] paused before {step}: a promotion is never started automatically. Start it from the page, then authorize the commands.")
            return
        if not isinstance(run.recheck, list) and not load(run.pid).get("auto_approve") and (why := next(x["suggest"] for x in steps_status(run.pid, run.agent) if x["name"] == step)):
            with LOCK:
                run.log.append(f"[auto] paused before {step}: it may not be needed ({why}) Skip it or run it from the page.")
            if run.pid in self.everything:
                self.everything[run.pid] = f"Paused before {run.agent} step {step}: it may not be needed ({why}) Skip it or run it from the page."
            return
        try:
            self.start(run.pid, run.agent, step, auto=True, recheck=run.recheck[1:] if isinstance(run.recheck, list) else None)
        except ValueError as e:
            with LOCK:
                run.log.append(f"[auto] stopped: {e}")
            if run.pid in self.everything:
                self.everything[run.pid] = f"Stopped before {run.agent} step {step}: {e}"


MANAGER = Manager()


def project_view(pid):
    p, run = load(pid), MANAGER.current(pid)
    r = run.info() if run else None
    live = [x.info() for x in MANAGER.active_runs(pid)]
    tracks = {}
    for agent in MODS:
        st = steps_status(pid, agent)
        for s in st:
            for q in live:
                if q["agent"] == agent and q["step"] == s["name"]:
                    s["status"], s["text"] = ("needs_you", "Needs you: " + q["pending"]["role"]) if q["pending"] else ("running", "Running")
        tracks[agent] = dict(steps=st, approved=sum(s["status"] == "approved" for s in st), skipped=sum(s["status"] == "skipped" for s in st),
                             total=len(counted(st)), next=next_step(pid, agent))
    hand = None
    cb = pdir(pid) / "coder" / "briefs"
    if (cb / "handoff-package.md").exists():
        try:
            iss = handoff.issues((cb / "review-report.md").read_text(), (cb / "test-report.md").read_text(), (cb / "pull-request.md").read_text())
        except OSError:
            iss = None
        dec = [json.loads(x) for x in (cb / "handoff-decisions.log").read_text().splitlines()] if (cb / "handoff-decisions.log").exists() else []
        hand = dict(ready=iss is not None, counts=handoff.counts_line(iss) if iss else "", needs_reason=handoff.needs_reason(iss) if iss else [],
                    decisions=dec[-3:])
    return dict(project=p, tracks=tracks, run=r, scope_tickets=scope_tickets(pid), parallel=[q["step"] for q in live], handoff=hand, incidents=sre_incidents(pid), run_cost=run_cost(pid), records=run_records(pid), timing=timing(pid), pipeline=pipeline(p), inputs=inputs_for(p, p.get("run_agents"), tracks), usage=usage(pid), budget=budget_state(pid, p), everything=MANAGER.everything.get(pid), routed=routed_findings(pid), dispositions=saved_dispositions(pid), waivers=review_agent.waiver_status(pdir(pid) / 'review' / 'briefs'))


def incident_action(pid, data):
    """Open an incident, select one or bring the latest service record into it. All by the SRE agent's own command, so the page and the command line cannot disagree."""
    if MANAGER.active(pid):
        raise ValueError("A step is running. Answer it or stop it first.")
    run = lambda *a: subprocess.run([sys.executable, str(ROOT / "agents" / "sre" / "agent.py"), "incident", *a], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                                    env=dict(os.environ, SDLC_WORKSPACE=str(pdir(pid))), cwd=str(pdir(pid)))
    p = load(pid)
    if data.get("select"):
        if data["select"] not in [i["id"] for i in sre_incidents(pid)]:
            raise ValueError("No such incident.")
        p["incident"] = data["select"]
        save(pid, p)
        return dict(incident=p["incident"], message="")
    if data.get("pin"):
        if not p.get("incident"):
            raise ValueError("Select an incident first.")
        r = run("pin", "--incident", p["incident"])
        if r.returncode:
            raise ValueError((r.stdout + r.stderr).strip()[-400:])
        return dict(incident=p["incident"], message=r.stdout.strip())
    title = (data.get("title") or "").strip()[:120]
    r = run("open", title)
    if r.returncode:
        raise ValueError((r.stdout + r.stderr).strip()[-500:])
    m = re.search(r"opened (INC-\d+-\d+)", r.stdout)
    p["incident"] = m.group(1)
    save(pid, p)
    return dict(incident=p["incident"], message=r.stdout.strip())


def handoff_decision(pid, data):
    cb = pdir(pid) / "coder" / "briefs"
    pkg_path = cb / "handoff-package.md"
    if not pkg_path.exists():
        raise ValueError("There is no handoff package yet. Run the Coder's handoff step first.")
    iss = handoff.issues((cb / "review-report.md").read_text(), (cb / "test-report.md").read_text(), (cb / "pull-request.md").read_text())
    d, name, reason = (data.get("decision") or "").strip(), (data.get("name") or "").strip(), (data.get("reason") or "").strip()
    if err := handoff.record_problem(d, name, reason, iss):
        raise ValueError(err + ".")
    pkg = pkg_path.read_text()
    m = re.search(r"Branch `([^`]+)` \(starting commit `([0-9a-f]+)`\)", pkg)
    rec = handoff.record(cb, pkg_path, m.group(1) if m else "", m.group(2) if m else "", iss, d, name, reason)
    if d == "approve":
        baseline.log_approval(cb, "handoff", pkg_path, handoff.REVIEWER, name if name == "auto:local" else "")
    return rec


# ------------------------------------------------------------------------------------------------ http

CLEAR_COOKIE = {"Set-Cookie": "sdlc_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict"}
POST_ROUTES = {"/api/login": "_login", "/api/logout": "_logout", "/api/setup": "_setup", "/api/password": "_password", "/api/logout-all": "_logout_all", "/api/delegations": "_delegate", "/api/operator-token": "_operator_token", "/api/users": "_add_user", "/api/projects": "_new_project"}
POST_PATTERNS = [(r"/api/delegations/([0-9a-f]+)/revoke", "_revoke"), (r"/api/users/([^/]+)/access", "_user_access"), (r"/api/users/([^/]+)/(disable|enable|password)", "_user_change"), (r"/api/projects/([^/]+)/(docs|settings|run|run-everything|respond|stop|handoff-decision|skip|incident|dispositions|rework|release-preview)", "_project")]
PROJECT_ACTIONS = {"docs": add_doc, "settings": settings, "skip": skip, "dispositions": save_dispositions, "incident": incident_action, "handoff-decision": handoff_decision}  # actions that only call one function


class Handler(BaseHTTPRequestHandler):
    server_version = "sdlc-web"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json", headers=None):
        data = body if isinstance(body, bytes) else (json.dumps(body) if ctype == "application/json" else body).encode()
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:")
        self.end_headers()
        self.wfile.write(data)

    def _session_token(self):
        try:
            c = SimpleCookie(self.headers.get("Cookie", ""))
            return c["sdlc_session"].value if "sdlc_session" in c else ""
        except Exception:  # noqa: BLE001  (a damaged cookie is just no cookie)
            return ""

    def who(self):
        return "operator" if self.source == "operator" else self.user["name"] if self.user else "page"

    def _login(self, data):
        try:
            token = users.login(data.get("username", ""), data.get("password", ""))
        except ValueError as e:
            audit.log("login", data.get("username", "")[:40] or "-", "failed", "page", str(e))
            return self._send(401, {"error": str(e)})
        u = users.session(token)
        audit.log("login", u["name"], "signed in", "page", users.label(u))
        self._send(200, me(u), headers={"Set-Cookie": f"sdlc_session={token}; Path=/; Max-Age={users.SESSION_SECONDS}; HttpOnly; SameSite=Strict"})

    def _setup(self, data):
        """The one-time setup: while no user exists, the first administrator is created from the page (this computer only) and signed in. After that this refuses."""
        if users.exists():
            raise PermissionError("Users already exist. An administrator creates further users.")
        made = users.add(data.get("name", ""), data.get("password", ""), admin=True)
        audit.log("user", made["name"], "create", made["name"], "first administrator, created from the setup screen")
        retire_operator_token_file()
        return self._login({"username": made["name"], "password": data.get("password", "")})

    def _need_admin(self):
        """Everything except answering approval prompts is for administrators once users exist. The operator token (a script on this computer) counts as an administrator."""
        if users.exists() and self.source != "operator" and not (self.user and self.user["kind"] == "admin"):
            raise PermissionError("Only an administrator can do this. Your account can approve or send back the prompts of its own agent.")

    def _mine(self, items, key):
        """Only the projects this user belongs to (everything for an administrator, the operator token, or while no users exist)."""
        if not users.exists() or self.source == "operator":
            return items
        return [x for x in items if users.can_see(self.user, x[key])]

    def _guard(self, post):
        self.user, self.source = None, "page"
        host = self.headers.get("Host", "")
        name = host.rsplit(":", 1)[0].lower()
        extra = name in EXTRA_HOSTS
        if name not in ("127.0.0.1", "localhost") and not extra:
            self._send(403, {"error": "Only 127.0.0.1, localhost and hosts in SDLC_EXTRA_HOSTS are allowed."})
            return False
        if post:
            origin = self.headers.get("Origin")
            allowed = {f"http://{host}"} | ({f"https://{host}"} if extra else set())
            if origin and origin not in allowed:
                self._send(403, {"error": "Cross-site request refused."})
                return False
            tok = self.headers.get("X-Token", "")
            if hmac.compare_digest(tok, TOKEN):
                self.source = "page"
            elif hmac.compare_digest(tok, OPERATOR_TOKEN):
                self.source = "operator"
            else:
                self._send(403, {"error": "Missing or wrong token. Reload the page."})
                return False
        if users.exists():
            self.user = users.session(self._session_token())
            path = urlparse(self.path).path
            open_paths = ("/", "/api/me", "/api/login", "/api/logout", "/api/setup")
            if path.startswith("/api/") and path not in open_paths and not self.user and self.source != "operator":
                self._send(401, {"error": "Sign in first."})
                return False
            pm = re.match(r"/api/projects/([^/]+)", path)
            if pm and self.source != "operator" and self.user and not users.can_see(self.user, pm.group(1)):
                self._send(404, {"error": "No such project."})  # same answer as for a project that does not exist: membership is not leaked
                return False
            if self.user and self.user.get("must_change") and path.startswith("/api/") and path not in ("/api/me", "/api/password", "/api/logout", "/api/logout-all"):
                self._send(403, {"error": "Change your password first: an administrator set it for you.", "must_change": True})
                return False
        return True

    def do_GET(self):
        if not self._guard(False):
            return
        u = urlparse(self.path)
        try:
            if u.path == "/":
                html = (ROOT / "web" / "index.html").read_text().replace("__TOKEN__", TOKEN)
                return self._send(200, html, "text/html")
            if u.path == "/api/me":
                return self._send(200, me(self.user))
            if u.path == "/api/users":
                self._need_admin()
                return self._send(200, [users.public(x) for x in users.load()])
            if u.path in ("/api/audit", "/api/audit.csv"):
                self._need_admin()
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                if u.path == "/api/audit":
                    return self._send(200, audit_view(q))
                body = audit_csv(audit_view(q, limit=100000)["rows"])
                return self._send(200, body, "text/csv", headers={"Content-Disposition": 'attachment; filename="audit.csv"'})
            if u.path == "/api/metrics":
                q = parse_qs(u.query)
                days = max(1, min(90, int((q.get("days") or ["7"])[0] or 7)))
                return self._send(200, metrics_view(lambda pid: not users.exists() or self.source == "operator" or users.can_see(self.user, pid), days))
            if u.path == "/api/tools":
                return self._send(200, tool_registry.registry())
            if u.path == "/api/delegations":
                me_ = (self.user or {}).get("name", "")
                admin = not users.exists() or self.source == "operator" or (self.user and self.user["kind"] == "admin")
                return self._send(200, [dict(x, active=users.is_active(x)) for x in reversed(users.delegations()) if admin or me_ in (x["frm"], x["to"])])
            if u.path == "/api/delegates":
                return self._send(200, [dict(name=x["name"], agent=x.get("agent")) for x in users.load() if x["kind"] == "agent" and not x.get("disabled") and x["name"] != (self.user or {}).get("name")])
            if u.path == "/api/roles":
                self._need_admin()
                return self._send(200, users.ROLES)
            if u.path == "/api/projects":
                return self._send(200, self._mine(project_rows(), "id"))
            m = re.fullmatch(r"/api/projects/([^/]+)/evidence", u.path)
            if m:
                return self._send(200, evidence(m.group(1)))
            if u.path == "/api/inbox":
                return self._send(200, self._mine(inbox(), "project"))
            m = re.fullmatch(r"/api/projects/([^/]+)", u.path)
            if m:
                return self._send(200, project_view(m.group(1)))
            m = re.fullmatch(r"/api/projects/([^/]+)/doc", u.path)
            if m:
                q = parse_qs(u.query)
                agent, file = (q.get("agent") or [""])[0], (q.get("file") or [""])[0]
                if agent not in READABLE or file not in READABLE[agent]:
                    return self._send(404, {"error": "No such document."})
                base = briefs_of(m.group(1), agent, next((n for n, v in MODS[agent].STEPS.items() if v[1] == file), None))
                if base is None:
                    return self._send(200, dict(file=file, text=""))
                f = base / file
                return self._send(200, dict(file=file, text=f.read_text(errors="replace") if f.exists() else ""))
            self._send(404, {"error": "Not found."})
        except PermissionError as e:
            self._send(403, {"error": str(e)})
        except KeyError as e:
            self._send(404, {"error": str(e).strip("'\"")})
        except ValueError as e:  # a bad query value (for example days=x)
            self._send(400, {"error": str(e)})

    def do_POST(self):
        if not self._guard(True):
            return
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            return self._send(413, {"error": "Too large."})
        try:
            data = json.loads(self.rfile.read(n) or b"{}")
            u = urlparse(self.path).path
            if u in POST_ROUTES:
                return getattr(self, POST_ROUTES[u])(data)
            for rx, handler in POST_PATTERNS:
                if m := re.fullmatch(rx, u):
                    return getattr(self, handler)(data, *m.groups())
            return self._send(404, {"error": "Not found."})
        except PermissionError as e:
            self._send(403, {"error": str(e)})
        except KeyError as e:
            self._send(404, {"error": str(e).strip("'\"")})
        except (ValueError, OSError, json.JSONDecodeError) as e:
            self._send(400, {"error": str(e)})

    # ---- POST handlers: one method per route (POST_ROUTES and POST_PATTERNS map paths to them) -----------------------------------------

    def _logout(self, data):
        users.logout(self._session_token())
        return self._send(200, {"ok": True}, headers=CLEAR_COOKIE)

    def _password(self, data):
        if not self.user:
            raise PermissionError("Sign in first.")
        users.change_password(self.user["name"], data.get("old", ""), data.get("new", ""))
        audit.log("user", self.user["name"], "changed own password", self.user["name"], "")
        return self._login({"username": self.user["name"], "password": data.get("new", "")})

    def _logout_all(self, data):
        if not self.user:
            raise PermissionError("Sign in first.")
        users.logout_all(self.user["name"])
        audit.log("user", self.user["name"], "signed out everywhere", self.user["name"], "")
        return self._send(200, {"ok": True}, headers=CLEAR_COOKIE)

    def _delegate(self, data):
        to = data.get("to", "")
        frm = data.get("from") if (users.exists() and self.user and self.user["kind"] == "admin") or self.source == "operator" else (self.user or {}).get("name")
        if not frm:
            raise PermissionError("Sign in as an approver, or as an administrator to arrange a backup for someone.")
        row = users.delegate(frm, to, data.get("until", ""), data.get("reason", ""), self.who())
        audit.log("user", self.who(), "delegate", f"{row['frm']} to {row['to']}", f"until {row['until']}: {row['reason']}")
        return self._send(200, row)

    def _operator_token(self, data):
        if not (self.user and self.user["kind"] == "admin"):
            raise PermissionError("Only a signed-in administrator can issue the operator token.")
        token = issue_operator_token()
        audit.log("user", self.user["name"], "issued the operator token", "operator", "the previous token no longer works")
        return self._send(200, {"token": token, "note": "Shown once. Scripts send it as the X-Token header. It stops working at the next server start, or when a new one is issued."})

    def _add_user(self, data):
        self._need_admin()
        kind, projects = data.get("kind"), data.get("projects")
        for x in projects or []:
            pdir(x)  # a project list may only name projects that exist
        made = users.add(data.get("name", ""), data.get("password", ""), kind == "admin", data.get("agent") or None, temporary=True, viewer=kind == "viewer",
                         roles=data.get("roles"), projects=projects, email=data.get("email"))
        audit.log("user", self.who(), "create", made["name"], f"{made['kind']} {made['agent'] or ''} roles={made['roles'] or 'all'} projects={made['projects'] if made['projects'] is not None else 'all'}".strip())
        retire_operator_token_file()
        return self._send(200, made)

    def _new_project(self, data):
        self._need_admin()
        return self._send(200, create(data))

    def _revoke(self, data, did):
        d = next((x for x in users.delegations() if x["id"] == did), None)
        if not d:
            raise KeyError("no such delegation")
        mine = self.user and self.user["name"] in (d["frm"], d["to"])
        if not (mine or self.source == "operator" or (self.user and self.user["kind"] == "admin")):
            raise PermissionError("Only the person who delegated, the person who received it, or an administrator can revoke it.")
        users.revoke(d["id"], self.who())
        audit.log("user", self.who(), "revoke delegation", f"{d['frm']} to {d['to']}", "")
        return self._send(200, {"ok": True})

    def _user_access(self, data, name):
        self._need_admin()
        for x in data.get("projects") or []:
            pdir(x)
        kw = {k: data[k] for k in ("roles", "projects") if k in data}
        out = users.set_access(name, **kw)
        audit.log("user", self.who(), "access", name, f"roles={out['roles'] or 'all'} projects={out['projects'] if out['projects'] is not None else 'all'}")
        return self._send(200, out)

    def _user_change(self, data, name, what):
        self._need_admin()
        out = users.set_password(name, data.get("password", ""), temporary=True) if what == "password" else users.set_disabled(name, what == "disable")
        audit.log("user", self.who(), what, name, "")
        return self._send(200, out)

    def _project(self, data, pid, act):
        pdir(pid)
        if act != "respond":
            self._need_admin()  # answering an approval prompt is the only thing an agent user may do
        if act in PROJECT_ACTIONS:
            return self._send(200, PROJECT_ACTIONS[act](pid, data))
        if act == "release-preview":
            return self._send(200, release_preview(pid))
        if act == "rework":
            return self._send(200, rework(pid, self.source))
        return getattr(self, "_" + act.replace("-", "_"))(data, pid)

    def _run_everything(self, data, pid):
        MANAGER.run_everything(pid, data.get("agents"))
        audit.log("run", self.source, "start", "run-everything", MANAGER.everything.get(pid) or "started", where=pdir(pid) / "audit.jsonl")
        return self._send(200, {"note": MANAGER.everything.get(pid)})

    def _run(self, data, pid):
        agent = data.get("agent")
        step = (data.get("recheck") or [None])[0] if data.get("recheck") else data.get("step") if data.get("step") not in (None, "next") else (next_step(pid, agent) if agent in MODS else None)
        if not step:
            return self._send(400, {"error": "Nothing to run: every step is approved, or the next one is waiting on an earlier step."})
        pick = [x for x in data.get("recheck") or [] if agent in MODS and x in stage_table(pid, agent)]
        if not MANAGER.active_runs(pid) and MANAGER.everything.get(pid) != "":  # "" means Run everything is still going
            MANAGER.base[pid] = usage(pid)["total"]  # a new run begins here; a step started inside Run everything keeps its run's start
        MANAGER.start(pid, agent, step, bool(data.get("auto")), pick[1:] if pick else None)
        audit.log("run", self.source, "start", f"{agent}:{step}", "auto" if data.get("auto") else "manual", where=pdir(pid) / "audit.jsonl")
        return self._send(200, {"started": step})

    def _respond(self, data, pid):
        run = MANAGER.current(pid)
        if users.exists() and self.source != "operator" and self.user["kind"] == "viewer":
            raise PermissionError("A viewer can read but not approve or send back.")
        if data.get("answer") not in ("y", "n") or not run:
            raise ValueError("Nothing is waiting for an answer.")
        if data["answer"] == "n" and not (data.get("feedback") or "").strip():
            raise ValueError("Say what should change when you send a draft back.")
        role = (run.pending or {}).get("role", "")
        if users.exists() and self.source != "operator":
            blocked = role.startswith("BLOCKED")  # a blocked prompt can only be sent back, whoever answers it
            # a blocked prompt can only be sent back, so which role it names does not matter; check against the user's own first role (or a delegator's)
            basis = users.basis(self.user, run.agent, role, pid) if not blocked else next((b for b in [users.basis(self.user, run.agent, r, pid) for r in (self.user.get("roles") or [""])] + [users.basis(self.user, run.agent, "", pid)] if b is not None), None)
            if basis is None:
                raise PermissionError(f"Your account ({users.label(self.user)}) cannot answer this prompt ({users.short(role) or 'no role'}, {run.agent} agent).")
            declared = self.user["name"] + (f" for {basis}" if basis else "")  # proven by the sign-in, not typed; "for" names the person whose delegation is used
        else:
            declared = data.get("approver") or ""
        run.respond(data["answer"], data.get("feedback") or "", self.source, declared)
        record_answer(pid, run, role, data["answer"], self.source, declared)
        return self._send(200, {"ok": True})

    def _stop(self, data, pid):
        MANAGER.everything.pop(pid, None)
        MANAGER.only.pop(pid, None)
        for q in MANAGER.active_runs(pid):
            q.auto = False
            q.stop()
        return self._send(200, {"ok": True})


# Extra host names the page may be reached by, for example the public name of a tunnel
# or reverse proxy: SDLC_EXTRA_HOSTS="my-name.ngrok-free.app". Exact names only, comma-separated.
# The server still listens on 127.0.0.1 only; a local tunnel or proxy (ngrok, a reverse proxy)
# forwards to it. Leave unset to allow localhost only.
EXTRA_HOSTS = {h.strip().lower() for h in os.environ.get("SDLC_EXTRA_HOSTS", "").split(",") if h.strip()}


def make_server(port=8765):
    PROJECTS.mkdir(parents=True, exist_ok=True)
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    args = sys.argv[1:]
    port = int(args[args.index("--port") + 1]) if "--port" in args else 8765
    srv = make_server(port)
    if not users.exists() or os.environ.get("SDLC_OPERATOR_TOKEN_FILE") == "1":
        operator_token_file().write_text(OPERATOR_TOKEN)
        operator_token_file().chmod(0o600)
    else:
        retire_operator_token_file()  # users exist: an administrator issues the operator token from the page when a script needs it
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print(f"AI SDLC web page: {url}\nProjects are stored in {PROJECTS}\nPress Ctrl+C to stop. Runs that are waiting for you stay at their prompt until you answer.")
    if "--no-open" not in args:
        try:
            import webbrowser
            webbrowser.open(url)
        except Exception:  # noqa: BLE001  (opening a browser is a convenience)
            pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        for r in [x for rs in MANAGER.runs.values() for x in rs]:
            if r.state in ("running", "awaiting"):
                r.stop()
