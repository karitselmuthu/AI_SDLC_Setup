#!/usr/bin/env python3
"""Portfolio scan: a cheap first look at many GitHub repositories. No model calls, and nothing from a repository is ever run: it is cloned (shallow) and its files are read.
  python portfolio.py scan [--owner NAME] [--only repo,repo] [--include-forks]   clone each repository and write portfolio/report.md and portfolio/results.json
  python portfolio.py report                                                     print the last report again
Per repository it records what is on disk (source, tests, CI, README, license, dependency files, Docker), whether secrets look committed (kind and file only, never the value),
and when it was last pushed. A level and a next action follow from fixed rules. It never says a repository is ready for release: nothing was run, so tests that exist are
"present, not run", and a person decides. Private repositories use the git login this computer already has (gh); nothing is pushed."""
import argparse
import json
import os
import pathlib
import re
import subprocess
import sys
from datetime import datetime, timezone

CODE = pathlib.Path(__file__).resolve().parent
ROOT = pathlib.Path(os.environ.get("SDLC_WORKSPACE") or CODE) / "portfolio"
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".idea", "site-packages", ".tox", ".mypy_cache"}
SRC_EXT = {".py", ".ts", ".tsx", ".js", ".jsx", ".java", ".go", ".rs", ".rb", ".php", ".cs", ".kt", ".swift", ".sh", ".scala", ".cpp", ".c"}
BINARY_EXT = {".png", ".jpg", ".jpeg", ".gif", ".pdf", ".zip", ".gz", ".ico", ".woff", ".woff2", ".pyc", ".bin", ".pt", ".safetensors", ".parquet", ".npy"}
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*\.py$|_test\.(py|go)$|\.(test|spec)\.(js|jsx|ts|tsx)$")
CI_PATH = re.compile(r"^\.github/workflows/[^/]+\.ya?ml$|^\.gitlab-ci\.yml$|^Jenkinsfile$|^azure-pipelines\.yml$|^\.circleci/config\.yml$")
MANIFESTS = {"requirements.txt", "pyproject.toml", "setup.py", "Pipfile", "package.json", "pom.xml", "build.gradle", "go.mod", "Cargo.toml", "Gemfile", "composer.json"}
LOCKS = {"poetry.lock", "uv.lock", "Pipfile.lock", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "go.sum", "Cargo.lock", "Gemfile.lock", "composer.lock"}
SECRETS = [("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")), ("private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
           ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")), ("API key (sk-)", re.compile(r"\bsk-[A-Za-z0-9_-]{24,}\b")),
           ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{20,}\b"))]
STALE_DAYS = 180
MAX_FILES, MAX_READ = 20000, 1_000_000
LEVELS = ("Tests and CI present", "Tests present, no CI", "No tests found", "No code")
NEXT = {"Tests and CI present": "Run its checks, then QA and Review.",
        "Tests present, no CI": "Run its checks and add CI, then Review.",
        "No tests found": "Add tests first (QA needs something to run). Review can still read the code.",
        "No code": "Nothing to assess."}


def walk(repo):
    out = []
    for dirpath, dirs, files in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        rel = pathlib.Path(dirpath).relative_to(repo)
        out += [(rel / f).as_posix() for f in files]
        if len(out) > MAX_FILES:
            break
    return out


def evidence(repo):
    """What is on disk, from files only. Secrets are reported as a kind and a file, never the value."""
    repo = pathlib.Path(repo)
    files = walk(repo)
    names = [pathlib.PurePosixPath(f) for f in files]
    readme = next((f for f in files if "/" not in f and f.lower().startswith("readme")), "")
    where = lambda f: "test or doc" if TEST_PATH.search(f) or f.endswith((".md", ".rst", ".txt")) or f.startswith(("docs/", "doc/")) else "code"
    secrets = [dict(file=f, kind=".env file committed", where="code") for f, n in zip(files, names)
               if n.name == ".env" or re.fullmatch(r"\.env\.(?!example|sample|template)[\w.-]+", n.name)]
    for f, n in zip(files, names):
        p = repo / f
        try:
            if n.suffix in BINARY_EXT or p.stat().st_size > MAX_READ:
                continue
            text = p.read_text(errors="ignore")
        except OSError:
            continue
        secrets += [dict(file=f, kind=kind, where=where(f)) for kind, rx in SECRETS
                    if any("example" not in m.group(0).lower() for m in rx.finditer(text))]  # the documented placeholder keys (AKIA...EXAMPLE) are not secrets
    return dict(files=len(files), source=sum(n.suffix in SRC_EXT and not TEST_PATH.search(f) for f, n in zip(files, names)), notebooks=sum(n.suffix == ".ipynb" for n in names),
                tests=sum(bool(TEST_PATH.search(f)) for f in files), ci=sum(bool(CI_PATH.match(f)) for f in files),
                readme_words=len((repo / readme).read_text(errors="ignore").split()) if readme else 0,
                license=any(n.name.upper().startswith(("LICENSE", "COPYING")) for n in names),
                manifest=sorted({n.name for n in names if n.name in MANIFESTS}), lock=any(n.name in LOCKS for n in names),
                docker=any(n.name.startswith("Dockerfile") for n in names), secrets=secrets)


def assess(meta, ev, now=None):
    """The level and next action from fixed rules. 'Present' tests were not run."""
    now = now or datetime.now(timezone.utc)
    level = ("No code" if not ev["source"] and not ev["notebooks"] else "Tests and CI present" if ev["tests"] and ev["ci"]
             else "Tests present, no CI" if ev["tests"] else "No tests found")
    pushed = datetime.fromisoformat(meta["pushedAt"].replace("Z", "+00:00")) if meta.get("pushedAt") else None
    days = (now - pushed).days if pushed else None
    concerns = []
    real = [x for x in ev["secrets"] if x["where"] == "code"]
    if real:
        concerns.append(f"{len(real)} possible committed secret(s) in code or config: check them, rotate if real, remove from history")
    if len(ev["secrets"]) > len(real):
        concerns.append(f"{len(ev['secrets']) - len(real)} key-shaped string(s) in tests or docs (probably fixtures)")
    if level != "No code":
        if ev["readme_words"] < 30:
            concerns.append("README missing or very short")
        if not ev["license"] and not meta.get("isPrivate"):
            concerns.append("public with no license")
        if not ev["manifest"]:
            concerns.append("no dependency file")
        elif not ev["lock"]:
            concerns.append("dependencies not pinned by a lock file")
        if meta.get("tags") == 0:
            concerns.append("never tagged or released")
        if days is not None and days > STALE_DAYS:
            concerns.append(f"not pushed for {days} days")
    return dict(level=level, concerns=concerns, next=NEXT[level], days_since_push=days)


def gh(args):
    r = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout, r.stderr


def list_repos(owner):
    rc, out, err = gh(["repo", "list", owner, "--limit", "200", "--json", "name,isPrivate,isArchived,isFork,pushedAt,description,url,primaryLanguage,licenseInfo"])
    if rc:
        sys.exit("gh could not list the repositories: " + err.strip()[-300:])
    return json.loads(out or "[]")


def tag_count(owner, name):
    rc, out, _ = gh(["api", f"repos/{owner}/{name}/tags?per_page=100", "--jq", "length"])
    return int(out.strip()) if rc == 0 and out.strip().isdigit() else None


def clone(owner, name, dest):
    """A shallow copy with the git login this computer has. An existing copy is brought up to date. Nothing in the repository is run."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    dest = pathlib.Path(dest)
    if (dest / ".git").is_dir():
        subprocess.run(["git", "-C", str(dest), "pull", "-q", "--ff-only"], capture_output=True, stdin=subprocess.DEVNULL, env=env, timeout=300)
        return True
    r = subprocess.run(["git", "clone", "-q", "--depth", "1", "--", f"https://github.com/{owner}/{name}.git", str(dest)], capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, env=env, timeout=300)
    return r.returncode == 0


def scan(owner, rows, repos_dir, clone=clone, tags=tag_count):
    results = []
    for meta in rows:
        name, dest = meta["name"], pathlib.Path(repos_dir) / meta["name"]
        row = dict(name=name, private=bool(meta.get("isPrivate")), fork=bool(meta.get("isFork")), archived=bool(meta.get("isArchived")),
                   language=(meta.get("primaryLanguage") or {}).get("name") or "-", pushed=meta.get("pushedAt", ""), description=meta.get("description") or "")
        if not clone(owner, name, dest):
            results.append(dict(row, level="Could not copy", concerns=["git clone failed (private and not logged in, or empty repository?)"], next="Check access.",
                                evidence={}, days_since_push=None))
            continue
        meta = dict(meta, tags=tags(owner, name))
        ev = evidence(dest)
        results.append(dict(row, evidence=ev, tags=meta["tags"], **assess(meta, ev)))
    return results


def report(results, owner=""):
    order = {lv: i for i, lv in enumerate((*LEVELS[:3], "Could not copy", LEVELS[3]))}
    rows = sorted(results, key=lambda r: (order.get(r["level"], 9), r["name"].lower()))
    counts = {lv: sum(r["level"] == lv for r in rows) for lv in (*LEVELS, "Could not copy") if any(r["level"] == lv for r in rows)}
    out = [f"# Portfolio scan{' of ' + owner if owner else ''}", "",
           f"Scanned {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}: {len(rows)} repositories. " + "; ".join(f"{v} {k.lower()}" for k, v in counts.items()) + ".", "",
           "Nothing was run. Tests that exist are *present, not run*; secret findings are a kind and a file, never the value. No repository is called ready for release: a person decides.", "",
           "| Repository | Level | Lang | Tests | CI | Secrets | Last push | Concerns | Next |", "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        ev, d = r.get("evidence") or {}, r.get("days_since_push")
        flags = (" (private)" if r["private"] else "") + (" (fork)" if r["fork"] else "") + (" (archived)" if r["archived"] else "")
        out.append(f"| {r['name']}{flags} | {r['level']} | {r['language']} | {ev.get('tests', '-')} | {ev.get('ci', '-')} | {sum(x['where'] == 'code' for x in ev['secrets']) if ev else '-'} | "
                   f"{f'{d} d ago' if d is not None else '-'} | {'; '.join(r['concerns']) or '-'} | {r['next']} |")
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Cheap, no-model scan of many GitHub repositories.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sc = sub.add_parser("scan")
    sc.add_argument("--owner")
    sc.add_argument("--only", help="comma-separated repository names")
    sc.add_argument("--include-forks", action="store_true")
    sub.add_parser("report")
    a = ap.parse_args(argv)
    if a.cmd == "report":
        f = ROOT / "report.md"
        print(f.read_text() if f.exists() else "No scan yet. Run: python portfolio.py scan")
        return
    owner = a.owner or gh(["api", "user", "--jq", ".login"])[1].strip()
    if not owner:
        sys.exit("Pass --owner NAME (or log in with gh).")
    rows = [r for r in list_repos(owner) if a.include_forks or not r.get("isFork")]
    if a.only:
        want = {x.strip().lower() for x in a.only.split(",")}
        rows = [r for r in rows if r["name"].lower() in want]
    ROOT.mkdir(parents=True, exist_ok=True)
    results = scan(owner, rows, ROOT / "repos")
    (ROOT / "results.json").write_text(json.dumps(results, indent=1))
    text = report(results, owner)
    (ROOT / "report.md").write_text(text)
    print(text)


if __name__ == "__main__":
    main()
