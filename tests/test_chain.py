import json
import subprocess

from sdlc import chain
from test_web import app, baseline, new, step, view, web  # noqa: F401  (the web fixture and helpers)


def _repo(tmp_path):
    for c in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
        subprocess.run(["git", "-C", str(tmp_path), *c], check=True)
    (tmp_path / "app.py").write_text("x = 1\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_app.py").write_text("def test(): pass\n")
    return tmp_path


def test_the_fingerprint_changes_with_production_code_but_not_with_tests(tmp_path, monkeypatch):
    monkeypatch.setattr(chain, "TTL", 0)
    repo = _repo(tmp_path)
    a = chain.code_fingerprint(repo)
    (repo / "tests" / "test_app.py").write_text("def test(): assert True\n")  # QA adds or changes tests
    (repo / "tests" / "test_new.py").write_text("def test_n(): pass\n")
    assert chain.code_fingerprint(repo) == a
    (repo / "app.py").write_text("x = 2\n")
    assert chain.code_fingerprint(repo) != a
    assert chain.code_fingerprint(tmp_path / "missing") == ""


def _fake_qa_approval(tmp_path, pid, upstream_hash):
    briefs = tmp_path / "projects" / pid / "qa" / "briefs"
    briefs.mkdir(parents=True, exist_ok=True)
    (briefs / "test-scope.md").write_text("# Scope\n")
    for role in app.qa_agent.STEPS["scope"][2]:
        baseline.log_approval(briefs, "scope", briefs / "test-scope.md", role)
    with open(tmp_path / "projects" / pid / "answers.log", "a") as f:
        f.write(json.dumps(dict(agent="qa", step="scope", role="r", answer="y", source="page", upstream=upstream_hash)) + "\n")


def test_a_qa_approval_goes_stale_when_the_code_it_was_given_changes(web, tmp_path, monkeypatch):
    pid = new(web)
    monkeypatch.setattr(app, "upstream", lambda p, a: "code-v1")
    _fake_qa_approval(tmp_path, pid, "code-v1")
    assert step(view(web, pid), "qa", "scope")["status"] == "approved"
    monkeypatch.setattr(app, "upstream", lambda p, a: "code-v2")  # the production code changed afterwards
    s = step(view(web, pid), "qa", "scope")
    assert s["status"] == "stale" and "code changed" in s["text"]
    st, ev = web("GET", f"/api/projects/{pid}/evidence")
    assert st == 200 and "qa:scope" in ev["stale_steps"] and {i["covers"] for i in ev["items"]} == {"scope", "design", "qa", "review", "release"}


def test_an_old_approval_without_a_recorded_hash_is_never_made_stale(web, tmp_path, monkeypatch):
    pid = new(web)
    monkeypatch.setattr(app, "upstream", lambda p, a: "code-v2")
    _fake_qa_approval(tmp_path, pid, "")  # approved before this check existed
    assert step(view(web, pid), "qa", "scope")["status"] == "approved"
