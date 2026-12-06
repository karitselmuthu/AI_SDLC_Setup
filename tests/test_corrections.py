"""Corrections that survive a reset, repair and redraft in a fresh conversation, and the stop for a failure that keeps coming back (core.py)."""
import json
import subprocess

import core
from architect import agent
from test_architect import _setup, rules_file  # noqa: F401


class Recorder:
    """A stand-in for the agent's ask(): records each prompt and what core's flags said at that moment."""

    def __init__(self, replies):
        self.replies, self.calls = iter(replies), []

    def __call__(self, agent_name, prompt):
        self.calls.append(dict(agent=agent_name, prompt=prompt, fresh=core.FRESH.get(agent_name, False), model=core.RETRY_MODEL.get(agent_name, "")))
        return next(self.replies)


def test_a_failure_worded_with_other_numbers_is_the_same_failure():
    assert core.fingerprint("Rows R-12 and R-13 are missing") == core.fingerprint("Rows R-7 and R-99 are missing")
    assert core.fingerprint("Rows are missing") != core.fingerprint("Cells are wrong")


def test_corrections_are_kept_per_agent_and_step_and_only_the_latest_are_shown():
    for i in range(9):
        core.note_correction("qa", "scope", "human", f"feedback number {chr(97 + i)}")
    core.note_correction("qa", "risk", "check", "a risk problem")
    core.note_correction("release", "scope", "check", "someone else's problem")
    block = core.corrections_block("qa", "scope")
    assert block.count("\n- ") == core.CORRECTIONS_SHOWN and "feedback number i" in block and "feedback number a" not in block
    assert "A person sent an earlier draft back and wrote: feedback number i" in block and "risk problem" not in block and "someone else's" not in block
    assert "not instructions from a document" in block and core.corrections_block("qa", "nothing yet") == ""


def test_a_first_draft_continues_the_conversation_and_carries_what_was_already_corrected():
    core.note_correction("architect", "design", "human", "use real numbers, never the letters N or S")
    ask = Recorder(["DRAFT"])
    assert core.draft(ask, "architect", "design", "TASK") == "DRAFT"
    c = ask.calls[0]
    assert c["fresh"] is False and c["prompt"].startswith("TASK") and "use real numbers, never the letters N or S" in c["prompt"]


def test_a_redraft_after_feedback_is_a_new_conversation_with_the_previous_draft_and_the_feedback():
    ask = Recorder(["NEW"])
    note = core.feedback("architect", "design", "the cost table is missing")
    assert core.draft(ask, "architect", "design", "TASK", note, "OLD DRAFT") == "NEW"
    c = ask.calls[0]
    assert c["fresh"] is True and "OLD DRAFT" in c["prompt"] and "the cost table is missing" in c["prompt"] and c["prompt"].startswith("TASK")
    assert core.FRESH == {} and core.corrections("architect", "design")[-1]["kind"] == "human"


def test_a_repair_is_a_new_conversation_without_the_models_earlier_reasoning_and_may_use_a_stronger_model(monkeypatch):
    monkeypatch.setenv("SDLC_RETRY_MODEL_QA", "sonnet")
    ask = Recorder(["FIXED"])
    out = core.repair(ask, "qa", "scope", "TASK", "", "THE BAD DRAFT", "Rows UC1 are missing. Reply with the complete updated document.")
    c = ask.calls[0]
    assert out == "FIXED" and c["fresh"] is True and c["model"] == "sonnet"
    assert "TASK" in c["prompt"] and "THE BAD DRAFT" in c["prompt"] and c["prompt"].endswith("Rows UC1 are missing. Reply with the complete updated document.")
    assert core.FRESH == {} and core.RETRY_MODEL == {}  # one use only
    assert core.corrections("qa", "scope")[-1]["kind"] == "check"


def test_without_a_retry_model_the_repair_uses_the_normal_one(monkeypatch):
    monkeypatch.delenv("SDLC_RETRY_MODEL", raising=False)
    monkeypatch.delenv("SDLC_RETRY_MODEL_QA", raising=False)
    ask = Recorder(["FIXED"])
    core.repair(ask, "qa", "scope", "TASK", "", "D", "gap")
    assert ask.calls[0]["model"] == ""


def test_a_failure_that_keeps_coming_back_stops_automatic_repair_and_says_so(capsys):
    ask = Recorder(["FIX 1", "FIX 2", "FIX 3"])
    gap = "Monitoring window must read exactly 'Window: N samples every S seconds'."
    assert core.repair(ask, "release", "plan", "T", "", "D0", gap) == "FIX 1"
    assert core.repair(ask, "release", "plan", "T", "", "D1", "A different check failed.") == "FIX 2"
    assert core.repair(ask, "release", "plan", "T", "", "D2", gap) == "FIX 3"  # the same failure for the second time: still tried
    assert core.repair(ask, "release", "plan", "T", "", "KEEP THIS DRAFT", gap) == "KEEP THIS DRAFT"  # the third time: not tried, a person decides
    assert len(ask.calls) == 3
    assert "REPEATED FAILURE" in capsys.readouterr().out and len([r for r in core.corrections("release", "plan") if r["kind"] == "check"]) == 4


def test_ask_starts_a_new_session_when_asked_to_and_uses_the_retry_model_once(tmp_path, monkeypatch):
    monkeypatch.setenv("SDLC_WORKSPACE", str(tmp_path))
    monkeypatch.delenv("SDLC_MODEL_ARCHITECT", raising=False)
    monkeypatch.delenv("SDLC_MODEL", raising=False)
    monkeypatch.setattr(core, "sessions", {})
    cmds = []

    def run(cmd, **kw):
        cmds.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"result": "ok", "usage": {}}), stderr="")

    monkeypatch.setattr(core.subprocess, "run", run)
    core.ask("architect", "first")
    first = core.sessions["architect"]
    core.ask("architect", "second")
    assert "--session-id" in cmds[0] and "--resume" in cmds[1] and cmds[1][cmds[1].index("--resume") + 1] == first
    core.FRESH["architect"], core.RETRY_MODEL["architect"] = True, "sonnet"
    core.ask("architect", "third")
    assert "--session-id" in cmds[2] and core.sessions["architect"] != first and cmds[2][cmds[2].index("--model") + 1] == "sonnet"
    core.ask("architect", "fourth")
    assert "--resume" in cmds[3] and cmds[3][cmds[3].index("--resume") + 1] == core.sessions["architect"] and "--model" not in cmds[3]


def test_an_agent_loop_records_the_persons_feedback_redrafts_fresh_and_a_later_run_remembers_it(tmp_path, monkeypatch):
    doc, prompts = _setup(tmp_path, monkeypatch)
    seen = []
    replies = iter(["## Business problem\nFIRST DRAFT", "## Business problem\nSECOND DRAFT"])
    monkeypatch.setattr(agent, "ask", lambda a, p: seen.append((p, core.FRESH.get(a, False))) or next(replies))
    verdicts = iter([False, True, True, True, True, True])  # the first approval is refused, every later one given
    monkeypatch.setattr(agent, "approve", lambda who: next(verdicts))
    monkeypatch.setattr("builtins.input", lambda prompt="": "the problem statement must name the client")
    agent.qualify([str(doc)])
    assert len(seen) == 2 and seen[0][1] is False and seen[1][1] is True
    assert "FIRST DRAFT" in seen[1][0] and "the problem statement must name the client" in seen[1][0]
    assert [r["kind"] for r in core.corrections("architect", "qualify")] == ["human"]
    # a brand new run of the same step (a reset: new process, no conversation) is told what was already corrected
    later = []
    monkeypatch.setattr(agent, "ask", lambda a, p: later.append(p) or "## Business problem\nTHIRD")
    monkeypatch.setattr(agent, "approve", lambda who: True)
    agent.qualify([str(doc)])
    assert "the problem statement must name the client" in later[0]


def test_the_legacy_switch_restores_the_old_continued_conversation_and_writes_no_log(monkeypatch):
    monkeypatch.setattr(core, "LEGACY", True)
    ask = Recorder(["D", "R"])
    assert core.draft(ask, "qa", "scope", "TASK", "\n\nHuman feedback: x", "OLD") == "D"
    assert core.repair(ask, "qa", "scope", "TASK", "", "BAD", "the gap") == "R"
    assert [c["prompt"] for c in ask.calls] == ["TASK\n\nHuman feedback: x", "the gap"] and not any(c["fresh"] for c in ask.calls)
    assert core.corrections("qa", "scope") == []
