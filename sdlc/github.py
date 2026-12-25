"""Read-only evidence from GitHub through the gh program: open issues for Work Intake, and the GitHub Actions runs of a commit for QA and Release.
Nothing here writes to GitHub. Every call returns (data, problem): when gh is missing, not signed in or the repository is not on GitHub, the problem says so and the
caller records the evidence as missing, never as passed."""
import json
import subprocess

TIMEOUT = 60


def gh_json(args):
    try:
        r = subprocess.run(["gh", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, f"gh could not run ({type(e).__name__})"
    if r.returncode:
        return None, "gh failed: " + (r.stderr.strip()[-200:] or f"exit {r.returncode}")
    try:
        return json.loads(r.stdout or "null"), ""
    except ValueError:
        return None, "gh returned something that is not JSON"


def git(repo, *args):
    try:
        r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def slug(repo):
    """'owner/name' of the repository's GitHub remote (origin), or '' when it has none."""
    url = git(repo, "remote", "get-url", "origin") if repo else ""
    for head in ("https://github.com/", "git@github.com:", "ssh://git@github.com/"):
        if url.startswith(head):
            name = url[len(head):].strip("/")
            return name[:-4] if name.endswith(".git") else name
    return ""


def issues(repo_slug, limit=200):
    """Open issues: number, title, body, labels, author, url, updatedAt."""
    return gh_json(["issue", "list", "--repo", repo_slug, "--state", "open", "--limit", str(limit), "--json", "number,title,body,labels,author,url,updatedAt"])


def ci_runs(repo_slug, sha):
    """The GitHub Actions runs of one commit (full sha)."""
    return gh_json(["run", "list", "--repo", repo_slug, "--commit", sha, "--limit", "50", "--json", "workflowName,status,conclusion,headSha,url,createdAt,event"])


def ci_state(runs, problem=""):
    """(state, evidence) for a commit's runs: OK when every workflow's latest run succeeded, UNMET when one failed, MISSING when none finished or none exist."""
    if problem:
        return "MISSING", f"CI results could not be read: {problem}"
    latest = {}
    for r in sorted(runs or [], key=lambda r: r.get("createdAt", "")):
        latest[r.get("workflowName") or "workflow"] = r  # a re-run replaces the earlier result of the same workflow
    if not latest:
        return "MISSING", "no GitHub Actions run for this commit"
    pending = [w for w, r in latest.items() if r.get("status") != "completed"]
    bad = [f"{w} ({r.get('conclusion') or 'no result'})" for w, r in latest.items() if r.get("status") == "completed" and r.get("conclusion") not in ("success", "skipped", "neutral")]
    if bad:
        return "UNMET", "failed: " + ", ".join(bad)
    if pending:
        return "MISSING", "still running: " + ", ".join(pending)
    return "OK", f"{len(latest)} workflow(s) passed: " + ", ".join(latest)


def ci_table(runs):
    rows = [f"| {r.get('workflowName', '')} | {r.get('status', '')} | {r.get('conclusion') or '-'} | {r.get('event', '')} | {r.get('url', '')} |"
            for r in sorted(runs or [], key=lambda r: r.get("createdAt", ""), reverse=True)]
    return ("| Workflow | Status | Conclusion | Event | Run |\n|---|---|---|---|---|\n" + "\n".join(rows)) if rows else "No run."
