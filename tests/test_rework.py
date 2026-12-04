import json

from test_web import app, new, web  # noqa: F401  (the web fixture and helper)

DEFECTS = """## Defects

| ID | Title | Severity (reasoning) | Confidence | Status |
|---|---|---|---|---|
| DEF1 | Host check bypass | High. The guard can be bypassed. | Potential | Fixed and retested |
| DEF2 | Logs contradict the claim | Medium. Documented claim is wrong. | Potential | Open |
| DEF3 | Cross-site POST accepted | Medium. | Potential | Waived by the tech lead |
"""


def _setup(tmp_path, pid, monkeypatch, routed=None, decided=()):
    qa = tmp_path / "projects" / pid / "qa" / "briefs"
    qa.mkdir(parents=True, exist_ok=True)
    (qa / "defect-report.md").write_text(DEFECTS)
    monkeypatch.setattr(app, "routed_findings", lambda p: routed if routed is not None else [dict(id="C1", severity="High", text="a | pipe in the text")])
    monkeypatch.setattr(app, "saved_dispositions", lambda p: [dict(finding=x) for x in decided])


def test_open_defects_and_undecided_findings_go_back_to_the_coder_with_their_evidence(web, tmp_path, monkeypatch):
    pid = new(web)
    _setup(tmp_path, pid, monkeypatch)
    st, r = web("POST", f"/api/projects/{pid}/rework", {})
    assert st == 200 and r == dict(round=1, items=2, file="inputs/rework.md")
    text = (tmp_path / "projects" / pid / "inputs" / "rework.md").read_text()
    assert "Round: 1 of 3" in text and "| DEF2 |" in text and "| C1 |" in text
    assert "DEF1" not in text and "DEF3" not in text  # fixed and waived defects are not sent back
    assert "qa/briefs/defect-report.md` sha256 " in text and "a / pipe" in text
    rows = [json.loads(x) for x in (tmp_path / "projects" / pid / "audit.jsonl").read_text().splitlines()]
    assert rows[-1]["kind"] == "decision" and rows[-1]["actor"] == "page" and rows[-1]["target"] == "rework round 1"


def test_a_decided_finding_is_not_sent_back_and_nothing_open_is_refused(web, tmp_path, monkeypatch):
    pid = new(web)
    _setup(tmp_path, pid, monkeypatch, routed=[dict(id="C1", severity="High", text="x")], decided=["C1"])
    (tmp_path / "projects" / pid / "qa" / "briefs" / "defect-report.md").write_text(DEFECTS.replace("| Open |", "| Fixed and retested |"))
    st, e = web("POST", f"/api/projects/{pid}/rework", {})
    assert st == 400 and "Nothing to send back" in e["error"]


def test_rework_is_bounded_and_then_a_person_must_decide(web, tmp_path, monkeypatch):
    pid = new(web)
    _setup(tmp_path, pid, monkeypatch)
    for n in (1, 2, 3):
        assert web("POST", f"/api/projects/{pid}/rework", {})[1]["round"] == n
    st, e = web("POST", f"/api/projects/{pid}/rework", {})
    assert st == 400 and "sent back 3 times" in e["error"] and "A person must decide" in e["error"]
