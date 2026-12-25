"""Local automation records machine decisions and stops on failed checks."""

import pathlib
from unittest import mock

import pytest

from sdlc import core
from web import app


def test_local_auto_approval_records_machine_actor_without_prompt(tmp_path, monkeypatch):
    monkeypatch.setenv("SDLC_AUTO_APPROVE", "local")
    draft = tmp_path / "draft.md"
    draft.write_text("## Status\nDraft")
    signed = []
    with mock.patch.object(core, "completion", return_value=[]), mock.patch.object(core.audit, "log"):
        assert core.sign("qualify", draft, ["Account lead", "Architect"], lambda role, actor: signed.append((role, actor)),
                         lambda role: pytest.fail(f"human prompt reached: {role}"))
    assert signed == [("Account lead", "auto:local"), ("Architect", "auto:local")]


def test_local_auto_approval_stops_on_unmet_checks_even_if_manual_blocking_was_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("SDLC_AUTO_APPROVE", "local")
    monkeypatch.setenv("SDLC_BLOCK_UNMET", "0")
    draft = tmp_path / "draft.md"
    draft.write_text("## Status\nDraft")
    with mock.patch.object(core, "completion", return_value=["missing required section"]), mock.patch.object(core.audit, "log"):
        with pytest.raises(SystemExit, match="checks not met"):
            core.sign("qualify", draft, ["Account lead"], lambda *_: pytest.fail("failed draft was signed"),
                      lambda *_: pytest.fail("human prompt reached"))


def test_automatic_approval_is_opt_in_per_project(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "PROJECTS", pathlib.Path(tmp_path))
    project = app.create(dict(name="Local draft", description="A local project with automated draft gates."))
    assert not project.get("auto_approve")
    with pytest.raises(ValueError, match="true or false"):
        app.settings(project["id"], dict(auto_approve="yes"))
    assert app.settings(project["id"], dict(auto_approve=True))["auto_approve"] is True
    assert app.settings(project["id"], dict(auto_approve=False))["auto_approve"] is False
