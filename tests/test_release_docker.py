"""Local Docker container release profile, container-image provenance and the promotion dry run. Stand-in `docker` and `curl` programs on PATH play a tiny container engine,
so nothing here needs Docker; the real engine is exercised by the scenario in docs/release/SCENARIOS.md."""
import json
import os
import stat
import sys

import pytest

from agents.release import docker_profile as D
from agents.release import agent as RL
from test_release import rl, plan, record, run, text, REQUEST, CROSS  # noqa: F401

NEW_ID, OLD_ID = "b" * 64, "a" * 64
PROFILE = dict(service="docker", image="todo-demo:1.0.1", previous_image="todo-demo:1.0.0", container="todo-demo", host_port=8081, container_port=8000, health_path="/health")
DOCKER = '''#!{py}
import json, os, sys
st_file = os.environ["FAKE_STATE"]
st = json.load(open(st_file))
a = sys.argv[1:]
open(os.environ["FAKE_LOG"], "a").write("docker " + " ".join(a) + "\\n")
def out(v): print(v); json.dump(st, open(st_file, "w")); sys.exit(0)
def fail(m): sys.stderr.write(m + "\\n"); sys.exit(1)
if a[0] == "info": out("27.0.0")
if a[:2] == ["image", "inspect"]:
    out("sha256:" + st["images"][a[2]]) if a[2] in st["images"] else fail("Error: No such image: " + a[2])
if a[0] == "rm": st["containers"].pop(a[-1], None); out("")
if a[0] == "run":
    name, image = a[a.index("--name") + 1], a[-1]
    if image not in st["images"]: fail("Unable to find image " + image)
    if name in st["containers"]: fail("Conflict. The container name is already in use")
    st["containers"][name] = image
    out("c0ffee")
if a[0] == "inspect": out("true") if a[-1] in st["containers"] else fail("Error: No such object")
fail("unexpected: " + " ".join(a))
'''
CURL = '''#!{py}
import json, os, sys
st = json.load(open(os.environ["FAKE_STATE"]))
open(os.environ["FAKE_LOG"], "a").write("curl " + " ".join(sys.argv[1:]) + "\\n")
if st.get("warmup", 0) > 0:  # a service that has just been started does not answer yet
    st["warmup"] -= 1
    json.dump(st, open(os.environ["FAKE_STATE"], "w"))
    sys.exit(7)
ok = [i for i in st["containers"].values() if st["healthy"].get(i)]
sys.exit(0 if ok else 22)
'''


def fake(path, body):
    path.write_text(body.replace("{py}", sys.executable))
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def dk(rl, tmp_path, monkeypatch):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    fake(bin_ / "docker", DOCKER)
    fake(bin_ / "curl", CURL)
    st = tmp_path / "docker-state.json"
    st.write_text(json.dumps(dict(images={PROFILE["image"]: NEW_ID, PROFILE["previous_image"]: OLD_ID}, containers={PROFILE["container"]: PROFILE["previous_image"]},
                                  healthy={PROFILE["image"]: True, PROFILE["previous_image"]: True})))
    monkeypatch.setenv("PATH", f"{bin_}:" + os.environ["PATH"])
    monkeypatch.setenv("FAKE_STATE", str(st))
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "calls.log"))
    prof = tmp_path / "docker.json"
    prof.write_text(json.dumps(PROFILE))
    f = dict(rl["f"], sha=NEW_ID)
    rl["req"].write_text(REQUEST.format(**f).replace("dist/app.tar", PROFILE["image"]).replace("production", "staging").replace("staging -> staging", "staging"))
    rows = [["Containers and orchestration", c, "Not covered: rehearsal on one computer"] for c in RL.A.CHECKS["Containers and orchestration"]]
    rl["docs"]["STEP 1"] = record(f, "staging").replace("dist/app.tar", PROFILE["image"])
    rl["docs"]["STEP 3"] = plan(m=rl["marker"], target_rows=CROSS + rows)
    return dict(rl, state=st, log=tmp_path / "calls.log", profile=prof, prof=PROFILE)


def state(d):
    return json.loads(d["state"].read_text())


def staged(d, upto="config"):
    RL.run_step("request", [str(d["req"])])
    run("readiness")
    RL.run_step("plan", [], None, str(d["profile"]))
    run("provenance", str(d["repo"]))
    if upto == "config":
        run("config", str(d["repo"]))


def test_the_docker_profile_is_checked_before_any_command_is_built():
    assert D.validate(PROFILE) == []
    for k, v, why in (("image", "Todo Demo:1", "local image name"), ("previous_image", PROFILE["image"], "different"), ("container", "bad name", "container"),
                      ("host_port", 80, "1024"), ("container_port", "8000", "whole number"), ("health_path", "health", "start with /"), ("service", "lambda", "docker")):
        assert why in "; ".join(D.validate({**PROFILE, k: v})), k
    assert D.validate("nope") == ["the Docker profile must be a JSON object"]
    with pytest.raises(ValueError, match="image"):
        D.commands({**PROFILE, "image": "UPPER"})


def test_the_generated_commands_publish_on_this_computer_only_drop_privileges_and_use_no_backticks():
    c = D.commands(PROFILE)
    allc = [x for k in ("promotion", "rollback") for _, x in c[k]] + [x[1] for x in c["health"]]
    assert not any("`" in x or "|" in x for x in allc)
    start = [x for _, x in c["promotion"] if x.startswith("docker run")][0]
    assert "-p 127.0.0.1:8081:8000" in start and "--cap-drop ALL" in start and "--read-only" in start and "--privileged" not in start and " -v " not in start
    assert c["promotion"][0][1].startswith("docker info") and PROFILE["image"] in start
    assert PROFILE["previous_image"] in [x for _, x in c["rollback"]][-1] and c["health"][0][3:] == ("1", "2")


def test_the_plan_step_uses_the_docker_profile_and_the_plan_passes_its_own_checks(dk):
    staged(dk)
    t = text(dk, "release-plan.md")
    assert "echo one" not in t and "docker run -d --name todo-demo" in t and RL.check_plan(dk["briefs"], t, None) == ""
    assert any("local Docker container" in p for p in dk["seen"]) and not any("AWS Lambda" in p for p in dk["seen"])


def test_provenance_locks_the_image_id_and_a_wrong_checksum_is_not_verified(dk):
    staged(dk)
    lock = json.loads((dk["briefs"] / "release-candidate.json").read_text())
    assert lock["kind"] == "image" and lock["sha256"] == NEW_ID and "container image ID" in text(dk, "provenance.md")
    bad = state(dk)
    bad["images"][PROFILE["image"]] = "c" * 64  # the declared checksum no longer matches the image
    dk["state"].write_text(json.dumps(bad))
    run("provenance", str(dk["repo"]))
    assert "MISMATCH" in text(dk, "provenance.md") and not (dk["briefs"] / "release-candidate.json").exists()


def test_promotion_replaces_the_container_with_the_new_image_and_records_it(dk):
    staged(dk)
    run("promote", str(dk["repo"]))
    t = text(dk, "deployment-log.md")
    assert "**PROMOTED.**" in t and t.count("PASS") == 4 and state(dk)["containers"] == {"todo-demo": PROFILE["image"]}
    calls = dk["log"].read_text().splitlines()
    first_promotion = next(i for i, c in enumerate(calls) if c.startswith("docker info"))
    assert any(c.startswith("docker rm -f todo-demo") for c in calls[first_promotion:]) and (dk["ws"] / "release/promotions.jsonl").exists()


def test_an_image_replaced_after_provenance_refuses_the_promotion_and_nothing_runs(dk):
    staged(dk)
    s = state(dk)
    s["images"][PROFILE["image"]] = "d" * 64  # the tag now points at a different image
    dk["state"].write_text(json.dumps(s))
    with pytest.raises(SystemExit, match="not the one that was locked"):
        run("promote", str(dk["repo"]))
    assert state(dk)["containers"] == {"todo-demo": PROFILE["previous_image"]}
    assert not any(c.startswith("docker run") or c.startswith("docker rm") for c in dk["log"].read_text().splitlines())


def test_a_bad_release_is_caught_by_monitoring_and_the_previous_image_is_put_back(dk):
    staged(dk)
    s = state(dk)
    s["healthy"][PROFILE["image"]] = False  # the new version starts but never answers
    dk["state"].write_text(json.dumps(s))
    run("promote", str(dk["repo"]))
    run("monitor", str(dk["repo"]))
    assert "**ROLLBACK.**" in text(dk, "rollout-health.md")
    run("rollback", False, str(dk["repo"]))
    assert "**RECOVERED.**" in text(dk, "recovery-record.md") and state(dk)["containers"] == {"todo-demo": PROFILE["previous_image"]}


def test_the_dry_run_shows_the_commands_and_the_checks_and_changes_nothing(dk, capsys):
    staged(dk)
    before = state(dk)
    run("promote", str(dk["repo"]), True)
    shown = capsys.readouterr().out
    assert "DRY RUN: nothing was run, authorized or recorded." in shown and "docker run -d --name todo-demo" in shown and "Every pre-flight check passes" in shown
    assert state(dk) == before  # nothing changed
    ran = [c for c in dk["log"].read_text().splitlines() if not c.startswith("docker image inspect")]  # the only docker call is the read-only image-ID re-check
    assert ran == []
    assert not (dk["briefs"] / "promotion-authorization.json").exists() and not (dk["ws"] / "release/promotions.jsonl").exists() and not (dk["briefs"] / "deployment-log.md").exists()
    assert "asked" not in dk  # the Release Manager was not asked to authorize anything


def test_the_dry_run_says_when_the_promotion_would_be_refused(dk, capsys):
    staged(dk)
    s = state(dk)
    s["images"][PROFILE["image"]] = "d" * 64
    dk["state"].write_text(json.dumps(s))
    run("promote", str(dk["repo"]), True)
    shown = capsys.readouterr().out
    assert "would be REFUSED" in shown and "not the one that was locked" in shown and state(dk)["containers"] == {"todo-demo": PROFILE["previous_image"]}


def test_the_dry_run_names_the_earlier_step_that_is_not_approved_yet(dk, capsys):
    RL.run_step("request", [str(dk["req"])])
    run("promote", str(dk["repo"]), True)
    assert "Promotion would be refused" in capsys.readouterr().out


def test_the_plan_prompt_does_not_ask_for_a_literal_window_placeholder_and_the_docker_note_gives_the_coverage(dk):
    assert "N samples every S seconds" not in (RL.PROMPTS / "plan.md").read_text() and "5 samples every 10 seconds" in (RL.PROMPTS / "plan.md").read_text()
    staged(dk)
    note = next(p for p in dk["seen"] if "local Docker container" in p)
    assert "Window: 5 samples every 5 seconds" in note and "Health check service answers its health path" in note and "do not call them placeholders" in note


def test_a_restarted_service_gets_time_to_settle_before_recovery_is_called_incomplete(dk):
    staged(dk)
    s = state(dk)
    s["healthy"][PROFILE["image"]] = False
    dk["state"].write_text(json.dumps(s))
    run("promote", str(dk["repo"]))
    run("monitor", str(dk["repo"]))
    s = state(dk)
    s["warmup"] = 2  # the previous version answers only on the third try, as a real container does
    dk["state"].write_text(json.dumps(s))
    run("rollback", False, str(dk["repo"]))
    t = text(dk, "recovery-record.md")
    assert "**RECOVERED.**" in t and "Checked 3 time(s)" in t


def test_a_service_that_never_recovers_is_still_reported_as_incomplete_after_the_retries(dk):
    staged(dk)
    s = state(dk)
    s["healthy"][PROFILE["image"]] = False
    s["healthy"][PROFILE["previous_image"]] = False  # the previous version is broken too
    dk["state"].write_text(json.dumps(s))
    run("promote", str(dk["repo"]))
    run("monitor", str(dk["repo"]))
    run("rollback", False, str(dk["repo"]))
    t = text(dk, "recovery-record.md")
    assert "RECOVERY INCOMPLETE OR UNSAFE" in t and f"Checked {RL.RECOVERY_TRIES} time(s)" in t
