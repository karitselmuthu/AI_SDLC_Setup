#!/usr/bin/env python3
"""Portfolio scan: a cheap first look at many GitHub repositories. No model calls, and nothing from a repository is ever run: it is cloned (shallow) and its files are read.
  python portfolio.py scan [--owner NAME] [--only repo,repo] [--include-forks]   clone each repository and write portfolio/report.md and portfolio/results.json
  python portfolio.py test [--only repo,repo] [--install-timeout S] [--test-timeout S]   run each repository's Python tests in a Docker container (see below)
  python portfolio.py report                                                     print the last report again
Container test run: the repository is copied to a throwaway folder (its .git is left out), dependencies are installed with the network on, then pytest runs with the network OFF.
The container gets no host environment variables, no host mounts except that copy, no Docker socket, runs as a non-root user with every capability dropped, a read-only root
file system, and limits on memory, CPUs and processes. Result per repository: PASS, FAIL (some tests failed; the cause is not analysed), BLOCKED (could not install, could
not import, collected nothing, or timed out: no verdict) or NOT RUN (stack not supported yet). Only Python repositories are supported so far.
Per repository it records what is on disk (source, tests, CI, README, license, dependency files, Docker), whether secrets look committed (kind and file only, never the value),
and when it was last pushed. A level and a next action follow from fixed rules. It never says a repository is ready for release: nothing was run, so tests that exist are
"present, not run", and a person decides. Private repositories use the git login this computer already has (gh); nothing is pushed."""
import argparse
import json
import os
import pathlib
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone

CODE = pathlib.Path(__file__).resolve().parent.parent  # the repository root (this file is in sdlc/)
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


# ---- container test run ----------------------------------------------------------------------------------------------------

IMAGE = "python:3.12-slim"
DEFAULT_INSTALL_TIMEOUT, DEFAULT_TEST_TIMEOUT = 900, 600
TAIL_LINES = 40
LIMITS = ["--memory", "3g", "--cpus", "2", "--pids-limit", "512", "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--read-only",
          "--tmpfs", "/tmp:rw,size=512m"]
NETWORK_HINT = re.compile(r"(?i)ConnectionError|getaddrinfo|Temporary failure in name resolution|Name or service not known|Network is unreachable|Max retries exceeded")
COUNTS = re.compile(r"(\d+) (passed|failed|errors?|skipped)")


def mask(text):
    for _, rx in SECRETS:
        text = rx.sub("[masked]", text)
    return text


def tail(text, n=TAIL_LINES):
    return mask("\n".join(text.strip().splitlines()[-n:]))


def docker_run(name, args, timeout):
    """(exit code, output, timed_out). A container that runs too long is removed."""
    try:
        r = subprocess.run(["docker", "run", "--rm", "--name", name, *args], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout + r.stderr, False
    except subprocess.TimeoutExpired as e:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, stdin=subprocess.DEVNULL)
        out = e.stdout.decode(errors="ignore") if isinstance(e.stdout, bytes) else (e.stdout or "")
        return None, out, True


def container_args(work, network, command):
    """Everything the container is given. No host environment is passed on, and the only mount is the throwaway copy."""
    arch = "linux/arm64" if platform.machine().lower() in ("arm64", "aarch64") else "linux/amd64"  # native to this machine: emulated images are slow and fragile
    return [*LIMITS, "--platform", arch, "--network", network, "--user", f"{os.getuid()}:{os.getgid()}", "-v", f"{work}:/work", "-w", "/work",
            "-e", "HOME=/tmp", "-e", "CI=1", "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "PIP_DISABLE_PIP_VERSION_CHECK=1", "-e", "PIP_NO_CACHE_DIR=1",
            "-e", "TMPDIR=/work/.tmp", "-e", "PYTHONPATH=/work/.deps:/work:/work/src", IMAGE, "sh", "-c", command]


def install_command(files):
    """pytest plus the repository's own requirements, installed into the copy (/work/.deps)."""
    if "requirements.txt" in files:
        return "python -m pip install --target /work/.deps pytest -r requirements.txt"
    if "pyproject.toml" in files or "setup.py" in files:
        return "python -m pip install --target /work/.deps pytest ."
    return "python -m pip install --target /work/.deps pytest"


def parse_counts(out):
    got = {}
    for line in reversed(out.strip().splitlines()):
        found = COUNTS.findall(line)
        if found and re.search(r"\bin [\d.]+s\b|\d+ (passed|failed|error)", line):
            for n, k in found:
                got["error" if k.startswith("error") else k] = int(n)
            break
    return got


def test_repo(repo, runner=docker_run, install_timeout=DEFAULT_INSTALL_TIMEOUT, test_timeout=DEFAULT_TEST_TIMEOUT, keep=False, workdir=None):
    """Run a Python repository's tests in a container. Returns a record; BLOCKED means no verdict, never a pass."""
    repo = pathlib.Path(repo)
    t0 = time.time()
    done = lambda status, reason, **kw: dict(status=status, reason=reason, secs=round(time.time() - t0), image=IMAGE, at=datetime.now(timezone.utc).isoformat(timespec="seconds"), **kw)
    top = set(os.listdir(repo))
    files = walk(repo)
    if not any(f.endswith(".py") and TEST_PATH.search(f) for f in files):
        return done("NOT RUN", "Node.js repository: only Python is supported so far" if "package.json" in top else "no Python tests found")
    base = pathlib.Path(workdir or ROOT / "work")  # under the home folder: a Colima or Docker Desktop VM shares that, not the system temp folder
    base.mkdir(parents=True, exist_ok=True)
    work = pathlib.Path(tempfile.mkdtemp(prefix="portfolio-", dir=base))
    try:
        shutil.copytree(repo, work, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".git", "node_modules", ".venv", "venv", "__pycache__"))
        (work / ".tmp").mkdir()  # pip downloads here (disk-backed), not into the small /tmp memory file system
        name = "portfolio-" + uuid.uuid4().hex[:10]
        rc, out, timed = runner(name + "-i", container_args(work, "bridge", install_command(top)), install_timeout)
        if timed:
            return done("BLOCKED", f"dependency install timed out after {install_timeout}s", tail=tail(out))
        if rc != 0:
            return done("BLOCKED", "dependency install failed", tail=tail(out))
        rc, out, timed = runner(name + "-t", container_args(work, "none", "python -m pytest -q -p no:cacheprovider"), test_timeout)
        counts = parse_counts(out)
        hint = "some failures look network-related; the test run has no network" if rc == 1 and NETWORK_HINT.search(out) else ""
        if timed:
            return done("BLOCKED", f"tests timed out after {test_timeout}s", tail=tail(out), counts=counts)
        status, reason = {0: ("PASS", ""), 1: ("FAIL", "some tests failed; the cause was not analysed"), 2: ("BLOCKED", "tests could not be collected (import or syntax errors)"),
                          5: ("BLOCKED", "pytest collected no tests")}.get(rc, ("BLOCKED", f"pytest stopped with exit code {rc}"))
        return done(status, reason, tail=tail(out), counts=counts, hint=hint)
    finally:
        if not keep:
            shutil.rmtree(work, ignore_errors=True)


def container_checks(repo, cmds, runner=docker_run, install_timeout=DEFAULT_INSTALL_TIMEOUT, timeout=DEFAULT_TEST_TIMEOUT, workdir=None):
    """Run QA's approved check commands in the same locked-down container (install with network, each command without). Python repositories only.
    Returns one record per command: cmd, rc, secs, tail (a result the caller records as it would a local run). A command that could not be run has rc 125 and a reason in `env`."""
    repo = pathlib.Path(repo)
    blocked = lambda why: [dict(cmd=c, rc=125, secs=0, tail=why, env=why) for c in cmds]
    top = set(os.listdir(repo))
    if "package.json" in top and not top & {"requirements.txt", "pyproject.toml", "setup.py"}:
        return blocked("the container run supports Python repositories only")
    base = pathlib.Path(workdir or ROOT / "work")
    base.mkdir(parents=True, exist_ok=True)
    work = pathlib.Path(tempfile.mkdtemp(prefix="qa-", dir=base))
    try:
        shutil.copytree(repo, work, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".git", "node_modules", ".venv", "venv", "__pycache__"))
        (work / ".tmp").mkdir()
        name = "qa-" + uuid.uuid4().hex[:10]
        rc, out, timed = runner(name + "-i", container_args(work, "bridge", install_command(top)), install_timeout)
        if timed or rc != 0:
            return blocked(("dependency install timed out" if timed else "dependency install failed in the container") + ":\n" + tail(out, 8))
        res = []
        for i, c in enumerate(cmds):
            t0 = time.time()
            rc, out, timed = runner(f"{name}-{i}", container_args(work, "none", c), timeout)
            res.append(dict(cmd=c, rc="timeout" if timed else rc, secs=round(time.time() - t0, 1), tail=tail(out), env=f"stopped after {timeout} seconds" if timed else ""))
        return res
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run_tests(results, repos_dir, only=None, runner=docker_run, **kw):
    """Run the container tests for every scanned repository that has tests (or just the ones named); the record goes into each result."""
    for r in results:
        if only and r["name"].lower() not in only:
            continue
        if not r.get("evidence", {}).get("tests"):
            continue
        r["test"] = test_repo(pathlib.Path(repos_dir) / r["name"], runner=runner, **kw)
    return results


def docker_ready():
    r = subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return r.returncode == 0 and bool(r.stdout.strip())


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


def ran(r):
    t = r.get("test")
    if not t:
        return "-"
    c = t.get("counts") or {}
    detail = f" {c.get('passed', 0)} passed" + (f", {c['failed']} failed" if c.get("failed") else "") if t["status"] in ("PASS", "FAIL") else ""
    return f"{t['status']}{detail}" + (f": {t['reason']}" if t["status"] in ("BLOCKED", "NOT RUN") else "")


def report(results, owner=""):
    order = {lv: i for i, lv in enumerate((*LEVELS[:3], "Could not copy", LEVELS[3]))}
    rows = sorted(results, key=lambda r: (order.get(r["level"], 9), r["name"].lower()))
    counts = {lv: sum(r["level"] == lv for r in rows) for lv in (*LEVELS, "Could not copy") if any(r["level"] == lv for r in rows)}
    out = [f"# Portfolio scan{' of ' + owner if owner else ''}", "",
           f"Scanned {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}: {len(rows)} repositories. " + "; ".join(f"{v} {k.lower()}" for k, v in counts.items()) + ".", "",
           "Tests that exist are *present, not run* unless the **Tests run** column says otherwise (`python portfolio.py test`: pytest in a container, network off). BLOCKED means no verdict, never a pass. Secret findings are a kind and a file, never the value. No repository is called ready for release: a person decides.", "",
           "| Repository | Level | Lang | Tests | CI | Tests run | Secrets | Last push | Concerns | Next |", "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        ev, d = r.get("evidence") or {}, r.get("days_since_push")
        flags = (" (private)" if r["private"] else "") + (" (fork)" if r["fork"] else "") + (" (archived)" if r["archived"] else "")
        out.append(f"| {r['name']}{flags} | {r['level']} | {r['language']} | {ev.get('tests', '-')} | {ev.get('ci', '-')} | {ran(r)} | {sum(x['where'] == 'code' for x in ev['secrets']) if ev else '-'} | "
                   f"{f'{d} d ago' if d is not None else '-'} | {'; '.join(r['concerns']) or '-'} | {r['next']} |")
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Cheap, no-model scan of many GitHub repositories.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sc = sub.add_parser("scan")
    sc.add_argument("--owner")
    sc.add_argument("--only", help="comma-separated repository names")
    sc.add_argument("--include-forks", action="store_true")
    ts = sub.add_parser("test")
    ts.add_argument("--only", help="comma-separated repository names")
    ts.add_argument("--install-timeout", type=int, default=DEFAULT_INSTALL_TIMEOUT)
    ts.add_argument("--test-timeout", type=int, default=DEFAULT_TEST_TIMEOUT)
    sub.add_parser("report")
    a = ap.parse_args(argv)
    if a.cmd == "test":
        res_file = ROOT / "results.json"
        if not res_file.exists():
            sys.exit("Run `python portfolio.py scan` first.")
        if not docker_ready():
            sys.exit("Docker is not running. Start it (for example `colima start`) and try again. Nothing was run.")
        results = json.loads(res_file.read_text())
        only = {x.strip().lower() for x in a.only.split(",")} if a.only else None
        run_tests(results, ROOT / "repos", only, install_timeout=a.install_timeout, test_timeout=a.test_timeout)
        res_file.write_text(json.dumps(results, indent=1))
        (ROOT / "report.md").write_text(report(results))
        print((ROOT / "report.md").read_text())
        return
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
