import json

from sdlc import audit
from agents.architect import baseline


def test_rows_are_chained_and_tampering_is_detected(tmp_path):
    f = tmp_path / "a.jsonl"
    for i in range(3):
        assert audit.log("run", "page", "start", f"s{i}", "ok", where=f)
    assert audit.verify(f) == (True, 3)
    rows = [json.loads(x) for x in f.read_text().splitlines()]
    assert [r["seq"] for r in rows] == [0, 1, 2] and rows[1]["prev"] == rows[0]["hash"]
    rows[1]["actor"] = "someone else"  # an edit in the middle
    f.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    assert audit.verify(f) == (False, 1)
    f.write_text(json.dumps(rows[0]) + "\n" + json.dumps(rows[2]) + "\n")  # a deleted row
    assert audit.verify(f)[0] is False


def test_a_strict_write_fails_loudly_and_a_normal_one_does_not(tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("x")
    where = blocked / "sub" / "a.jsonl"  # a parent that is a file: cannot be created
    assert audit.log("run", "a", "b", where=where) is False
    try:
        audit.log("run", "a", "b", where=where, strict=True)
        raise AssertionError("should have raised")
    except OSError:
        pass


def test_an_approval_is_audited_with_who_what_and_the_content_hash(tmp_path):
    briefs = tmp_path / "briefs"
    briefs.mkdir()
    (briefs / "x.md").write_text("draft")
    baseline.log_approval(briefs, "qualify", briefs / "x.md", "Account lead")
    baseline.log_skip(briefs, "assess", briefs / "x.md", "Pat", "not needed")
    rows = [json.loads(x) for x in audit.path().read_text().splitlines()]
    assert [(r["kind"], r["actor"], r["target"]) for r in rows] == [("approval", "Account lead", "qualify:x.md"), ("skip", "Pat", "assess:x.md")]
    assert rows[0]["result"] == baseline.sha256(briefs / "x.md")[:16]


def test_a_release_command_is_recorded_and_is_not_run_when_it_cannot_be_recorded(tmp_path, monkeypatch):
    from agents.release import agent as R
    marker = tmp_path / "ran"
    r = R.run_cmd(f"touch {marker}", tmp_path)
    assert r["rc"] == 0 and marker.exists()
    rows = [json.loads(x) for x in audit.path().read_text().splitlines()]
    assert [(x["kind"], x["action"]) for x in rows] == [("tool_call", "start"), ("tool_call", "end")] and rows[1]["result"] == "rc=0"
    marker.unlink()
    monkeypatch.setenv("SDLC_AUDIT_LOG", str(marker / "no" / "log.jsonl"))  # unwritable: the parent is not a directory
    marker.write_text("x")
    r = R.run_cmd(f"echo hi > {tmp_path}/out", tmp_path)
    assert r["rc"] == "audit-failed" and not (tmp_path / "out").exists()
