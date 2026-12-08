"""portfolio.py: a no-model, run-nothing scan of many repositories. What matters: levels and concerns come from files and fixed rules, a secret is reported as a kind and a
file and never as its value, a repository is never called ready, and a failed clone is reported instead of skipped."""
import json
import pathlib

import pytest
from datetime import datetime, timezone

from sdlc import portfolio as P

NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def isolated_root(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "ROOT", tmp_path / "pf")  # working copies go under the test's own folder, never the real portfolio/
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
    assert names[0].startswith("good") and names[-1].startswith("bare") and "present, not run" in "\n".join(md)
    assert "(private)" in "\n".join(md) and "git clone failed" in "\n".join(md)


# ---- the container test run, with the Docker call replaced by a recording stand-in --------------------------------------------

PYTEST_OK = "..\n2 passed in 0.10s\n"
PYTEST_FAIL = "F.\n1 failed, 1 passed in 0.20s\n"


def fake(replies, calls):
    def run(name, args, timeout):
        calls.append((name, args, timeout))
        return replies.pop(0)
    return run


def pyrepo(tmp_path, **extra):
    return make(tmp_path / "r", {"app.py": "x=1\n", "tests/test_app.py": "def test_x():\n    pass\n", "requirements.txt": "requests\n", ".git/config": "secret-remote\n", **extra})


def test_a_passing_run_installs_with_the_network_and_tests_without_it_on_a_copy(tmp_path):
    calls = []
    rec = P.test_repo(pyrepo(tmp_path), runner=fake([(0, "ok", False), (0, PYTEST_OK, False)], calls))
    assert rec["status"] == "PASS" and rec["counts"] == {"passed": 2}
    (_, install, _), (_, run, _) = calls
    assert install[install.index("--network") + 1] == "bridge" and run[run.index("--network") + 1] == "none"
    assert "requirements.txt" in install[-1] and install[-1].startswith("python -m pip install") and run[-1].startswith("python -m pytest")


def test_the_container_is_locked_down_and_gets_only_a_copy_of_the_repository(tmp_path):
    repo = pyrepo(tmp_path)
    calls = []
    P.test_repo(repo, runner=fake([(0, "", False), (0, PYTEST_OK, False)], calls))
    args = calls[1][1]
    joined = " ".join(args)
    for flag in ("--cap-drop ALL", "--security-opt no-new-privileges", "--read-only", "--pids-limit", "--memory", "--cpus", "--user"):
        assert flag in joined, flag
    mounts = [args[i + 1] for i, a in enumerate(args) if a == "-v"]
    assert len(mounts) == 1 and not mounts[0].startswith(str(repo)) and mounts[0].endswith(":/work")  # a throwaway copy, never the clone itself
    assert "docker.sock" not in joined and "--privileged" not in joined
    envs = [args[i + 1].split("=")[0] for i, a in enumerate(args) if a == "-e"]
    assert set(envs) <= {"HOME", "CI", "PYTHONDONTWRITEBYTECODE", "PIP_DISABLE_PIP_VERSION_CHECK", "PIP_NO_CACHE_DIR", "PYTHONPATH", "TMPDIR"}  # no host environment is passed on


def test_the_copy_leaves_out_git_and_is_removed_afterwards(tmp_path):
    seen = {}

    def run(name, args, timeout):
        work = pathlib.Path([args[i + 1] for i, a in enumerate(args) if a == "-v"][0].split(":")[0])
        seen["exists"], seen["git"], seen["work"] = work.exists(), (work / ".git").exists(), work
        return (0, PYTEST_OK, False)

    P.test_repo(pyrepo(tmp_path), runner=run)
    assert seen["exists"] and not seen["git"] and not seen["work"].exists()


def test_failures_blocks_and_timeouts_are_told_apart_and_only_a_pass_is_a_pass(tmp_path):
    repo = pyrepo(tmp_path)
    t = lambda replies: P.test_repo(repo, runner=fake(replies, []))
    assert t([(0, "", False), (1, PYTEST_FAIL, False)])["status"] == "FAIL"
    assert t([(0, "", False), (1, PYTEST_FAIL, False)])["counts"] == {"failed": 1, "passed": 1}
    b = t([(1, "ERROR: no matching distribution\n", False)])
    assert b["status"] == "BLOCKED" and b["reason"] == "dependency install failed" and "no matching distribution" in b["tail"]
    assert t([(None, "", True)])["reason"].startswith("dependency install timed out")
    assert t([(0, "", False), (2, "ImportError\n", False)])["status"] == "BLOCKED"
    assert t([(0, "", False), (5, "no tests ran\n", False)])["reason"] == "pytest collected no tests"
    assert t([(0, "", False), (None, "", True)])["status"] == "BLOCKED"


def test_output_is_masked_and_a_network_hint_is_given_for_failures_that_look_network_related(tmp_path):
    out = f"E ConnectionError: Max retries exceeded\nKEY={KEY}\n1 failed in 0.1s\n"
    rec = P.test_repo(pyrepo(tmp_path), runner=fake([(0, "", False), (1, out, False)], []))
    assert KEY not in json.dumps(rec) and "[masked]" in rec["tail"] and "network" in rec["hint"]


def test_unsupported_stacks_are_not_run_and_say_why(tmp_path):
    node = make(tmp_path / "n", {"package.json": "{}", "src/a.test.js": "test('x', () => {})"})
    assert P.test_repo(node, runner=fake([], []))["status"] == "NOT RUN" and "Node.js" in P.test_repo(node, runner=fake([], []))["reason"]
    assert P.test_repo(make(tmp_path / "e", {"a.py": "x=1"}), runner=fake([], []))["reason"] == "no Python tests found"


def test_run_tests_touches_only_repositories_with_tests_and_the_report_shows_the_result(tmp_path):
    results = [dict(name="a", private=False, fork=False, archived=False, language="Python", level="Tests present, no CI", concerns=[], next="n", days_since_push=1,
                    evidence=dict(tests=2, ci=0, secrets=[])),
               dict(name="b", private=False, fork=False, archived=False, language="Python", level="No tests found", concerns=[], next="n", days_since_push=1,
                    evidence=dict(tests=0, ci=0, secrets=[]))]
    make(tmp_path / "repos" / "a", {"app.py": "x=1\n", "tests/test_app.py": "def test_x():\n    pass\n"})
    P.run_tests(results, tmp_path / "repos", runner=fake([(0, "", False), (1, PYTEST_FAIL, False)], []))
    assert results[0]["test"]["status"] == "FAIL" and "test" not in results[1]
    md = P.report(results)
    assert "FAIL 1 passed, 1 failed" in md and "| - |" in md


def test_the_working_copy_is_made_under_the_portfolio_folder_and_the_image_matches_the_machine(tmp_path):
    seen = {}

    def run(name, args, timeout):
        seen["mount"] = [args[i + 1] for i, a in enumerate(args) if a == "-v"][0].split(":")[0]
        seen["platform"] = args[args.index("--platform") + 1]
        return (0, PYTEST_OK, False)

    P.test_repo(pyrepo(tmp_path), runner=run)
    assert seen["mount"].startswith(str(P.ROOT / "work")) and seen["platform"] in ("linux/arm64", "linux/amd64")


def test_qa_checks_run_in_the_container_with_the_network_off_and_each_result_is_recorded(tmp_path):
    calls = []
    res = P.container_checks(pyrepo(tmp_path), ["pytest -q", "ruff check ."], runner=fake([(0, "", False), (0, "ok", False), (1, "E501\n", False)], calls))
    assert [(r["cmd"], r["rc"]) for r in res] == [("pytest -q", 0), ("ruff check .", 1)] and res[0]["env"] == ""
    nets = [c[1][c[1].index("--network") + 1] for c in calls]
    assert nets == ["bridge", "none", "none"] and calls[1][1][-1] == "pytest -q"


def test_a_failed_install_or_an_unsupported_stack_blocks_every_check_with_a_reason(tmp_path):
    res = P.container_checks(pyrepo(tmp_path), ["pytest"], runner=fake([(1, "no matching distribution\n", False)], []))
    assert res[0]["rc"] == 125 and "install failed" in res[0]["env"]
    node = make(tmp_path / "n", {"package.json": "{}"})
    assert "Python repositories only" in P.container_checks(node, ["npm test"], runner=fake([], []))[0]["env"]


def test_the_qa_agent_uses_the_container_only_when_asked(tmp_path, monkeypatch):
    from agents.qa import agent as Q
    monkeypatch.setattr(P, "container_checks", lambda repo, cmds: [dict(cmd=c, rc=1, secs=0, tail="boom", env="") for c in cmds])
    monkeypatch.setenv("SDLC_QA_CONTAINER", "1")
    out = Q.run_recorded(tmp_path, ["x"])
    assert out[0]["rc"] == 1 and out[0]["attempts"] == [1]
