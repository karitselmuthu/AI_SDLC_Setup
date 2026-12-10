import pytest


@pytest.fixture(autouse=True)
def _audit_log_in_tmp(tmp_path, monkeypatch):
    """Tests must not write into the real audit log."""
    monkeypatch.setenv("SDLC_AUDIT_LOG", str(tmp_path / "audit-test.jsonl"))


@pytest.fixture(autouse=True)
def _corrections_log_in_tmp(tmp_path, monkeypatch):
    """Tests must not write corrections into the real project folder."""
    monkeypatch.setenv("SDLC_CORRECTIONS_LOG", str(tmp_path / "corrections-test.jsonl"))


@pytest.fixture(autouse=True)
def _no_run_leaks(tmp_path, monkeypatch):
    """A test that opens a run must not leak it into the next test, and run records go to the test's own folder."""
    from sdlc import core
    monkeypatch.setenv("SDLC_RUNS_LOG", str(tmp_path / "runs-test.jsonl"))
    yield
    core.RUN.clear()
    core.SPENT["usd"] = 0.0


@pytest.fixture(autouse=True)
def _approval_rules_off_unless_a_test_turns_them_on(monkeypatch):
    """The older tests approve several roles with one scripted answer and never look at the checks; the approval-rule tests turn the rules on themselves."""
    monkeypatch.setenv("SDLC_SEPARATION", "0")
    monkeypatch.setenv("SDLC_BLOCK_UNMET", "0")
    monkeypatch.setenv("SDLC_EVAL_GATE", "0")  # the Release agent's evaluation gate; tests/test_evalgate.py turns it on
    monkeypatch.delenv("SDLC_APPROVER_FILE", raising=False)
    monkeypatch.delenv("SDLC_APPROVER", raising=False)


@pytest.fixture(autouse=True)
def _users_file_in_tmp(tmp_path, monkeypatch):
    """The page tests must not see the real web/users.json: no users means the page's older open mode, which is what the older tests expect."""
    monkeypatch.setenv("SDLC_USERS_FILE", str(tmp_path / "users-test.json"))
    monkeypatch.setenv("SDLC_OPERATOR_TOKEN_PATH", str(tmp_path / "operator-token-test"))  # code that retires the operator token file must never touch the real one
    try:
        import users
        users.SESSIONS.clear()
        users._LOADED[0] = None
        users.FAILS.clear()
    except ImportError:
        pass
