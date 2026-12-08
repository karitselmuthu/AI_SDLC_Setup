"""Tool-call logging (core.parse_reply and the events in the run record) and the tool registry (tool_registry.py, tool_registry.json)."""
import json
import subprocess
import sys

from sdlc import core
from sdlc import tool_registry

RESULT = dict(type="result", result="## Status\nok", total_cost_usd=0.01, num_turns=3, usage={}, permission_denials=[dict(tool_name="Bash", tool_input=dict(command="git push origin main"))])
STREAM = "\n".join(json.dumps(x) for x in (
    dict(type="system", subtype="init"),
    dict(type="assistant", message=dict(content=[dict(type="tool_use", id="t1", name="Read", input=dict(file_path="/w/inputs/notes.md"))])),
    dict(type="user", message=dict(content=[dict(type="tool_result", tool_use_id="t1", content="SECRET FILE TEXT")])),
    dict(type="assistant", message=dict(content=[dict(type="tool_use", id="t2", name="Bash", input=dict(command="git push origin main"))])),
    dict(type="user", message=dict(content=[dict(type="tool_result", tool_use_id="t2", content="denied", is_error=True)])),
    RESULT))


def test_parse_reply_lists_tool_calls_with_a_hash_of_the_result_and_never_the_result_text():
    d, calls = core.parse_reply(STREAM)
    assert d["result"] == "## Status\nok"
    assert [(c["tool"], c["target"], c["error"]) for c in calls] == [("Read", "/w/inputs/notes.md", False), ("Bash", "git push origin main", True)]
    assert len(calls[0]["result_sha"]) == 12 and "SECRET" not in json.dumps(calls)


def test_a_single_json_object_still_parses_with_no_tool_calls_and_garbage_still_raises():
    d, calls = core.parse_reply(json.dumps(dict(result="x")))
    assert d["result"] == "x" and calls == []
    for bad in ("Error: usage limit", "", "[1]"):
        try:
            core.parse_reply(bad)
            assert False, bad
        except ValueError:
            pass


def test_a_model_call_records_each_tool_call_and_each_denial_in_the_run_record(monkeypatch, tmp_path):
    monkeypatch.setenv("SDLC_WORKSPACE", str(tmp_path))
    monkeypatch.setenv("SDLC_RUNS_LOG", str(tmp_path / "runs.jsonl"))
    monkeypatch.setattr(core, "sessions", {})
    core.AGENTS["t"] = dict(role="r", tools=core.RO)
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: type("R", (), dict(stdout=STREAM))())
    monkeypatch.setattr(sys, "argv", ["/x/qa/agent.py", "scope"])
    with core.traced("qa", "scope"):
        assert core.ask("t", "p") == "## Status\nok"
    rows = [json.loads(x) for x in (tmp_path / "runs.jsonl").read_text().splitlines()]
    ev = lambda n: [r for r in rows if r["event"] == n]
    assert [(r["tool"], r["error"]) for r in ev("tool_call")] == [("Read", False), ("Bash", True)]
    assert ev("tool_denied")[0]["target"] == "git push origin main"
    mc = ev("model_call")[0]
    assert (mc["tool_calls"], mc["tool_errors"], mc["denied"]) == (2, 1, 1) and mc["policy"] == core.policy_hash(core.AGENTS["t"])
    assert "tool_denied" in core.audit.path().read_text()


def test_the_command_asks_for_the_stream_with_tool_events():
    import inspect
    assert '"stream-json", "--verbose"' in inspect.getsource(core.ask)


def test_the_registry_file_matches_every_agent_policy_in_the_code():
    saved = json.loads(tool_registry.FILE.read_text())
    assert tool_registry.differences(tool_registry.registry(), saved) == [], "an agent's tools or allowed commands changed: review it, then python3 tool_registry.py write"


def test_no_agent_may_use_a_tool_outside_the_known_set_and_none_has_bash_without_an_allow_list():
    reg = tool_registry.registry()
    known = {"Read", "Grep", "Glob", "Edit", "Write", "Bash"}
    for name, a in reg["agents"].items():
        tools = set(a["tools"].split(","))
        assert tools <= known, (name, tools - known)
        assert "Bash" not in tools or a["allow"], f"{name} has Bash with no allow list"
    assert any(x.startswith("Bash(git push") for x in reg["deny_for_all"])


def test_the_registry_differences_name_the_agent_that_changed():
    reg = tool_registry.registry()
    saved = json.loads(json.dumps(reg))
    saved["agents"]["review"]["tools"] = "Read"
    assert tool_registry.differences(reg, saved) and "review" in tool_registry.differences(reg, saved)[0]


def test_the_command_line_check_passes_on_the_checked_in_file():
    r = subprocess.run([sys.executable, "-m", "sdlc.tool_registry", "check"], capture_output=True, text=True, cwd=str(tool_registry.FILE.parent.parent))
    assert r.returncode == 0 and "matches" in r.stdout
