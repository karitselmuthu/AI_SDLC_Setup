"""portfolio.py: a no-model, run-nothing scan of many repositories. What matters: levels and concerns come from files and fixed rules, a secret is reported as a kind and a
file and never as its value, a repository is never called ready, and a failed clone is reported instead of skipped."""
import json
from datetime import datetime, timezone

import portfolio as P

NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)
KEY = "AKIA" + "ABCDEFGHIJKLMNOP"  # shaped like an AWS key, built here so no real credential is in the repository


def make(root, files):
    for rel, text in files.items():
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    return root


def test_tests_and_ci_make_the_best_level_and_nothing_is_called_ready(tmp_path):
    repo = make(tmp_path, {"app.py": "x = 1\n", "tests/test_app.py": "def test_x():\n    pass\n", ".github/workflows/ci.yml": "on: push\n",
                           "README.md": "word " * 40, "LICENSE": "MIT", "requirements.txt": "x\n"})
    ev = P.evidence(repo)
    a = P.assess(dict(pushedAt="2026-12-01T00:00:00Z", tags=2), ev, NOW)
    assert a["level"] == "Tests and CI present" and a["next"].startswith("Run its checks") and "ready" not in json.dumps(a).lower()
    assert ev["tests"] == 1 and ev["ci"] == 1 and ev["source"] == 1


def test_levels_follow_the_files(tmp_path):
    lv = lambda files: P.assess(dict(pushedAt="2026-12-01T00:00:00Z"), P.evidence(make(tmp_path / str(len(files)) / str(sorted(files)), files)), NOW)["level"]
    assert lv({"a.py": "x=1"}) == "No tests found"
    assert lv({"a.py": "x=1", "test_a.py": "def test_a(): pass"}) == "Tests present, no CI"
    assert lv({"README.md": "hello"}) == "No code"
    assert lv({"nb.ipynb": "{}"}) == "No tests found"  # a notebook is code to look at, with nothing to run against


def test_a_secret_is_reported_as_a_kind_and_a_file_and_never_as_its_value(tmp_path):
    repo = make(tmp_path, {"app.py": f'KEY = "{KEY}"\n', ".env": "TOKEN=abc\n", "ok.py": "x=1\n"})
    ev = P.evidence(repo)
    kinds = {(s["file"], s["kind"]) for s in ev["secrets"]}
    assert ("app.py", "AWS access key") in kinds and (".env", ".env file committed") in kinds and len(ev["secrets"]) == 2
    assert KEY not in json.dumps(ev) and "abc" not in json.dumps(ev)
    assert any("possible committed secret" in c for c in P.assess(dict(pushedAt="2026-12-01T00:00:00Z"), ev, NOW)["concerns"])


def test_key_shaped_strings_in_tests_and_docs_are_fixtures_and_the_documented_placeholder_is_ignored(tmp_path):
    repo = make(tmp_path, {"app.py": "x=1\n", "tests/test_k.py": f'K = "{KEY}"\n', "docs/guide.md": f"key {KEY}\n", "cfg.py": 'K = "AKIAIOSFODNN7EXAMPLE"\n'})
    ev = P.evidence(repo)
    assert {(s["file"], s["where"]) for s in ev["secrets"]} == {("tests/test_k.py", "test or doc"), ("docs/guide.md", "test or doc")}  # the EXAMPLE key is ignored
    c = P.assess(dict(pushedAt="2026-12-01T00:00:00Z"), ev, NOW)["concerns"]
    assert not any("in code or config" in x for x in c) and any("probably fixtures" in x for x in c)


def test_concerns_are_listed_from_the_evidence_and_the_metadata(tmp_path):
    ev = P.evidence(make(tmp_path, {"a.py": "x=1\n"}))
    c = P.assess(dict(pushedAt="2026-01-01T00:00:00Z", isPrivate=False, tags=0), ev, NOW)["concerns"]
    for want in ("README missing", "public with no license", "no dependency file", "never tagged", "not pushed for"):
        assert any(want in x for x in c), want
    private = P.assess(dict(pushedAt="2026-12-01T00:00:00Z", isPrivate=True), ev, NOW)["concerns"]
    assert not any("license" in x for x in private)


def test_node_modules_and_binary_files_are_not_read(tmp_path):
    repo = make(tmp_path, {"a.py": "x=1\n", "node_modules/x/key.js": f'k="{KEY}"\n'})
    (repo / "model.pt").write_bytes(KEY.encode())
    assert P.evidence(repo)["secrets"] == []


def test_the_scan_reports_a_failed_clone_and_sorts_the_report_by_level(tmp_path):
    rows = [dict(name="good", pushedAt="2026-12-01T00:00:00Z", isPrivate=True, primaryLanguage={"name": "Python"}),
            dict(name="locked", pushedAt="2026-12-01T00:00:00Z", isPrivate=True), dict(name="bare", pushedAt="2026-12-01T00:00:00Z")]

    def clone(owner, name, dest):
        if name == "locked":
            return False
        make(dest, {"a.py": "x=1\n", "test_a.py": "def test_a(): pass"} if name == "good" else {"README.md": "hi"})
        return True

    res = P.scan("me", rows, tmp_path / "repos", clone=clone, tags=lambda o, n: 1)
    assert {r["name"]: r["level"] for r in res} == {"good": "Tests present, no CI", "locked": "Could not copy", "bare": "No code"}
    md = P.report(res, "me").splitlines()
    names = [l.split("|")[1].strip() for l in md if l.startswith("| ") and "Repository" not in l]
    assert names[0].startswith("good") and names[-1].startswith("bare") and "Nothing was run" in "\n".join(md)
    assert "(private)" in "\n".join(md) and "git clone failed" in "\n".join(md)
