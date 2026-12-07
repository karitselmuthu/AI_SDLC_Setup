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
    import core
    monkeypatch.setenv("SDLC_RUNS_LOG", str(tmp_path / "runs-test.jsonl"))
    yield
    core.RUN.clear()
    core.SPENT["usd"] = 0.0
