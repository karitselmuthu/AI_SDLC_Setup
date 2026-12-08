"""The local container deployment scenario kit (scenarios/local_container). Docker is replaced by a stand-in that records the calls; git is real."""
import importlib.util
import json
import pathlib
import subprocess
from datetime import datetime, timezone

from agents.release import agent as RL
from agents.release import docker_profile as D

SPEC = importlib.util.spec_from_file_location("setup_scenario", pathlib.Path(__file__).resolve().parents[1] / "scenarios" / "local_container" / "setup_scenario.py")
S = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(S)
NOW = datetime(2026, 12, 6, 10, 0, tzinfo=timezone.utc)


def fake_run(calls):
    def run(cmd, **kw):
        if cmd[0] != "docker":
            return subprocess.run(cmd, **kw)
        calls.append(cmd)
        out = ("sha256:" + ({"1.0.0": "a", "1.0.1": "b", "1.0.2": "c"}[cmd[3].split(":")[1]]) * 64) if cmd[1:3] == ["image", "inspect"] else ""
        return subprocess.CompletedProcess(cmd, 0, stdout=out + "\n", stderr="")
    return run


def test_the_request_has_every_field_the_release_agent_copies_and_a_window_that_is_open_now():
    t = S.request_text("1.0.1", "1.0.0", "abc123", "b" * 64, NOW)
    fields = {k: v for k, v in (line.split(": ", 1) for line in t.splitlines() if ": " in line and not line.startswith("#"))}
    for k in RL.FIELDS:
        assert k in fields, k
    assert fields["Artifact"] == "todo-demo:1.0.1" and fields["Checksum"] == "b" * 64 and fields["Target environment"] == "staging" and fields["Promotion path"] == "staging"
    start, end, _ = RL.window(fields["Release window"])
    assert start < NOW.replace(tzinfo=None) < end


def test_the_profiles_are_valid_for_the_docker_generator():
    for version, bad, previous in S.RELEASES:
        if previous:
            assert D.validate(S.profile(version, previous)) == []


def test_setup_builds_three_images_with_the_bad_one_marked_and_writes_a_request_and_profile_per_release(tmp_path):
    calls = []
    res = S.setup(tmp_path / "w", run=fake_run(calls), now=NOW)
    builds = [c for c in calls if c[1] == "build"]
    assert [c[c.index("-t") + 1] for c in builds] == ["todo-demo:1.0.0", "todo-demo:1.0.1", "todo-demo:1.0.2"]
    assert [[a for a in c if a.startswith("BAD=")] for c in builds] == [["BAD=0"], ["BAD=0"], ["BAD=1"]]
    assert set(res) == {"1.0.0", "1.0.1", "1.0.2"} and "request" not in res["1.0.0"]
    commit = subprocess.run(["git", "-C", str(tmp_path / "w"), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    req = pathlib.Path(res["1.0.1"]["request"]).read_text()
    assert f"Source commit: {commit}" in req and f"Checksum: {'b' * 64}" in req
    prof = json.loads(pathlib.Path(res["1.0.2"]["profile"]).read_text())
    assert prof["image"] == "todo-demo:1.0.2" and prof["previous_image"] == "todo-demo:1.0.1"


def test_running_setup_again_reuses_the_repository(tmp_path):
    S.setup(tmp_path / "w", run=fake_run([]), now=NOW)
    again = S.setup(tmp_path / "w", run=fake_run([]), now=NOW)
    assert again["1.0.1"]["image_id"] == "b" * 64
