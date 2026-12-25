"""Read-only GitHub evidence: open issues for Work Intake (sdlc/github.py, triage import --github) and GitHub Actions runs for QA and Release. No network: gh is faked."""
import json
import subprocess

import pytest

from sdlc import core, github
from agents.qa import agent as Q
from agents.release import agent as RL
from agents.triage import agent as T


def repo_with_remote(tmp_path, url):
    r = tmp_path / "repo"
    r.mkdir()
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    if url:
        subprocess.run(["git", "-C", str(r), "remote", "add", "origin", url], check=True)
    return r


@pytest.mark.parametrize("url, want", [("https://github.com/acme/shop.git", "acme/shop"), ("git@github.com:acme/shop.git", "acme/shop"),
                                       ("https://github.com/acme/shop", "acme/shop"), ("https://gitlab.com/acme/shop.git", ""), ("", "")])
def test_slug_reads_only_a_github_origin(tmp_path, url, want):
    assert github.slug(repo_with_remote(tmp_path, url)) == want


def run(wf, status="completed", conclusion="success", t="2026-12-25T10:00:00Z"):
    return dict(workflowName=wf, status=status, conclusion=conclusion, createdAt=t, url=f"https://github.com/acme/shop/actions/runs/{wf}", event="push")


def test_ci_state_uses_each_workflows_latest_run():
    assert github.ci_state([run("CI"), run("Lint")]) == ("OK", "2 workflow(s) passed: CI, Lint")
    assert github.ci_state([run("CI", conclusion="failure"), run("CI", t="2026-12-25T11:00:00Z")])[0] == "OK"  # a passing re-run replaces the failure
    assert github.ci_state([run("CI"), run("CI", conclusion="failure", t="2026-12-25T11:00:00Z")]) == ("UNMET", "failed: CI (failure)")
    assert github.ci_state([run("CI", status="in_progress", conclusion="")]) == ("MISSING", "still running: CI")
    assert github.ci_state([]) == ("MISSING", "no GitHub Actions run for this commit")
    assert github.ci_state(None, "gh failed: not logged in") == ("MISSING", "CI results could not be read: gh failed: not logged in")


ISSUE = dict(number=12, title="Add guest checkout", url="https://github.com/acme/shop/issues/12", author=dict(login="ann"),
             labels=[dict(name="security"), dict(name="priority: P1"), dict(name="risk:medium")],
             body="Guests should check out without an account.\r\n\r\n## Acceptance criteria\r\n- [ ] A guest can pay with a card\r\n- [x] The order email is sent\r\n\r\n"
                  "## Out of scope\r\nSaved addresses\r\n\r\n## Dependencies\r\n#7, #9\r\n\r\n## Notes\r\nSee the design doc.")


def test_a_github_issue_becomes_an_issue_record_with_its_sections_labels_and_link():
    i = T.norm_issue(T.from_github(ISSUE), "github:acme/shop", "tracker")
    assert (i["id"], i["requester"], i["priority"], i["url"]) == ("GH-12", "ann", "P1", "https://github.com/acme/shop/issues/12")
    assert i["acceptance"] == ["A guest can pay with a card", "The order email is sent"]  # task-list boxes stripped
    assert i["scope"] == "Saved addresses" and i["dependencies"] == ["GH-7", "GH-9"]
    assert i["description"].startswith("Guests should check out") and "Notes\nSee the design doc." in i["description"]
    assert i["labels"] == ["security", "priority: P1", "risk:medium"]
    assert T.risk(i) == ("high", "mentions 'security'")  # a label counts as risk evidence; the stated medium cannot lower it


def test_import_reads_a_github_repository_and_stops_when_gh_cannot(tmp_path, monkeypatch):
    monkeypatch.setattr(T, "HERE", tmp_path / "triage")
    monkeypatch.setattr(T.C, "signoff", lambda *a, **k: True)
    monkeypatch.setattr(github, "issues", lambda slug: ([ISSUE], ""))
    T.run_import([], github_repo="acme/shop")
    [rec] = json.loads((tmp_path / "triage" / "briefs" / "issues.json").read_text())
    assert (rec["id"], rec["source"], rec["origin"]) == ("GH-12", "github:acme/shop", "tracker")
    assert "| GH-12 | Add guest checkout | github:acme/shop | tracker |" in (tmp_path / "triage" / "briefs" / "issue-register.md").read_text()
    monkeypatch.setattr(github, "issues", lambda slug: (None, "gh failed: not logged in"))
    with pytest.raises(SystemExit, match="not logged in"):
        T.run_import([], github_repo="acme/shop")


def test_qa_shows_ci_beside_local_checks_only_for_a_github_repository(tmp_path, monkeypatch):
    r = repo_with_remote(tmp_path, "https://github.com/acme/shop.git")
    subprocess.run(["git", "-C", str(r), "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    seen = []
    monkeypatch.setattr(github, "ci_runs", lambda slug, sha: (seen.append((slug, sha)), ([run("CI", conclusion="failure")], ""))[1])
    text = Q.ci_evidence(r)
    assert seen == [("acme/shop", github.git(r, "rev-parse", "HEAD"))]
    assert "## CI results (GitHub Actions, read-only)" in text and "**UNMET**, failed: CI (failure)" in text and "not counted in them" in text
    (tmp_path / "other").mkdir()
    assert Q.ci_evidence(repo_with_remote(tmp_path / "other", "")) == ""  # not on GitHub: no CI section


def gate_names(briefs):
    return {g[0]: g for g in RL.gates(briefs)}


def test_release_has_a_ci_gate_for_a_github_repository_that_can_be_switched_off(tmp_path, monkeypatch):
    monkeypatch.setenv("SDLC_EVAL_GATE", "0")
    r = repo_with_remote(tmp_path, "https://github.com/acme/shop.git")
    subprocess.run(["git", "-C", str(r), "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    sha = github.git(r, "rev-parse", "HEAD")
    briefs = tmp_path / "release" / "briefs"
    briefs.mkdir(parents=True)
    (briefs / "inputs.json").write_text(json.dumps(dict(repo=str(r))))
    (briefs / "release-record.md").write_text(f"## Release\n| Field | Value |\n|---|---|\n| Source commit | `{sha[:10]}` |\n")
    monkeypatch.setattr(github, "ci_runs", lambda slug, s: ([run("CI")], "") if s == sha else ([], ""))
    g = gate_names(briefs)["CI passed for the source commit"]
    assert g[1:3] == ("MET", "1 workflow(s) passed: CI") and g[4] is False  # blocks production only, like the other evidence gates
    monkeypatch.setattr(github, "ci_runs", lambda slug, s: ([run("CI", conclusion="failure")], ""))
    assert gate_names(briefs)["CI passed for the source commit"][1] == "UNMET"
    monkeypatch.setenv("SDLC_CI_GATE", "0")
    assert "CI passed for the source commit" not in gate_names(briefs)
    monkeypatch.delenv("SDLC_CI_GATE")
    subprocess.run(["git", "-C", str(r), "remote", "remove", "origin"], check=True)
    assert "CI passed for the source commit" not in gate_names(briefs)  # not on GitHub: no CI gate
