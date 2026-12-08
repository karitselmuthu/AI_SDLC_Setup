"""The optional use-case audit (agents/qa/agent.py, step "usecases"): the model lists use cases, code checks every citation against the repository and computes each
status. A use case cannot be reported as found, implemented or tested without evidence that exists."""
import json

import pytest

from agents.qa import agent as Q
from test_web import app, new, web  # noqa: F401  (the web fixture and helper)

README = "# Shop\n\nCustomers can place an order and pay by card.\nAdmins can refund an order.\n"
CODE = "def place_order(cart):\n    return cart\n\n\ndef refund(order):\n    return order\n"
TESTS = "from shop import place_order\n\n\ndef test_place_order():\n    assert place_order([1]) == [1]\n"
HEAD = ["ID", "Use case", "Source", "Code", "Tests", "Status"]


def table(rows):
    return "| " + " | ".join(HEAD) + " |\n|---|---|---|---|---|---|\n" + "\n".join("| " + " | ".join(r) + " |" for r in rows) + "\n"


def doc(rows):
    return "## Status\nDraft.\n## Use cases\n" + table(rows) + "## Open questions\nNone.\n## Limitations\nNone.\n"


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "README.md").write_text(README)
    (tmp_path / "shop.py").write_text(CODE)
    (tmp_path / "test_shop.py").write_text(TESTS)
    return tmp_path


GOOD = [["UC1", "Place an order", 'README.md:3 "place an order and pay by card"', "shop.py#place_order", "test_shop.py::test_place_order", "Implemented and tested"],
        ["UC2", "Refund an order", 'README.md:4 "Admins can refund an order"', "shop.py#refund", "none", "Implemented, no test found"]]


def test_a_use_case_whose_citations_all_check_out_is_accepted(repo):
    assert Q.check_usecases(None, doc(GOOD), repo) == ""


def test_a_quote_that_is_not_in_the_file_or_a_symbol_that_does_not_exist_is_sent_back(repo):
    bad = [["UC1", "Place an order", 'README.md:3 "customers can pay by bitcoin"', "shop.py#place_order", "none", "Implemented, no test found"],
           ["UC2", "Refund", 'README.md:4 "Admins can refund an order"', "shop.py#cancel_order", "none", "Documented, no code found"]]
    fix = Q.check_usecases(None, doc(bad), repo)
    assert "UC1: these citations do not check out" in fix and "bitcoin" in fix and "UC2: these citations do not check out" in fix and "cancel_order" in fix


def test_the_status_is_computed_from_the_citations_not_taken_from_the_model(repo):
    wrong = [["UC1", "Place an order", 'README.md:3 "place an order and pay by card"', "shop.py#place_order", "none", "Implemented and tested"]]
    assert "UC1: Status must be 'Implemented, no test found'" in Q.check_usecases(None, doc(wrong), repo)
    only_code = [["UC1", "Refund", "none", "shop.py#refund", "none", "Implemented, no test found"]]
    assert "Status must be 'Code only, undocumented'" in Q.check_usecases(None, doc(only_code), repo)
    only_doc = [["UC1", "Pay", 'README.md:3 "pay by card"', "none", "none", "Documented, no code found"]]
    assert Q.check_usecases(None, doc(only_doc), repo) == ""


def test_a_path_that_leaves_the_repository_is_never_evidence(repo, tmp_path_factory):
    outside = tmp_path_factory.mktemp("elsewhere") / "secret.py"
    outside.write_text("def place_order():\n    pass\n")
    row = [["UC1", "x", "none", f"../{outside.parent.name}/secret.py#place_order", "none", "Code only, undocumented"]]
    assert "no source and no code that check out" in Q.check_usecases(None, doc(row), repo)


def test_a_use_case_with_no_evidence_and_a_missing_section_are_both_reported(repo):
    fix = Q.check_usecases(None, "## Status\nDraft.\n## Use cases\n" + table([["UC1", "Magic", "none", "none", "none", "Implemented and tested"]]), repo)
    assert "no source and no code" in fix and "Open questions" in fix and "Limitations" in fix


def test_the_summary_counts_come_from_the_verified_citations(repo):
    s = Q.usecase_summary(doc(GOOD), repo)
    assert "| Implemented and tested | 1 |" in s and "| Implemented, no test found | 1 |" in s and "| Total | 2 |" in s


def test_the_step_needs_a_repository_has_no_prerequisite_and_is_optional():
    assert "usecases" in Q.NEEDS_REPO and "usecases" in Q.OPTIONAL and Q.STEPS["usecases"][3] == [] and (Q.PROMPTS / "usecases.md").exists()


def test_an_optional_step_nobody_started_changes_no_totals_and_is_never_next(web):
    pid = new(web)
    t = web("GET", f"/api/projects/{pid}")[1]["tracks"]["qa"]
    uc = next(s for s in t["steps"] if s["name"] == "usecases")
    assert uc["optional"] is True and uc["status"] == "todo" and uc["label"].startswith("Use-case audit")
    assert t["total"] == len(t["steps"]) - 1 and t["next"] != "usecases"
    assert app.counted([dict(optional=True, status="todo"), dict(optional=True, status="draft"), dict(optional=False, status="todo")]) == [
        dict(optional=True, status="draft"), dict(optional=False, status="todo")]  # started (draft) optional steps count; unstarted ones do not


def test_an_approved_optional_step_counts_like_any_other(monkeypatch, web):
    pid = new(web)
    real = app.steps_status

    def fake(p, agent):
        st = real(p, agent)
        if agent == "qa":
            st[0] = dict(st[0], status="approved")
        return st

    monkeypatch.setattr(app, "steps_status", fake)
    t = web("GET", f"/api/projects/{pid}")[1]["tracks"]["qa"]
    assert t["total"] == len(t["steps"]) and t["approved"] == 1


def test_the_step_runs_through_the_engine_repairs_once_and_appends_the_computed_summary(repo, tmp_path, monkeypatch):
    import subprocess
    from agents.coder import agent as C
    for c in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@x.invalid", "commit", "-qm", "init"]):
        subprocess.run(["git", "-C", str(repo), *c], check=True, capture_output=True)
    monkeypatch.setattr(Q, "HERE", tmp_path / "qa")
    replies = [doc([["UC1", "Place an order", 'README.md:3 "customers can pay by bitcoin"', "shop.py#place_order", "none", "Implemented, no test found"]]), doc(GOOD)]
    seen = []
    monkeypatch.setattr(Q, "ask", lambda agent, prompt: (seen.append(prompt), replies[min(len(seen) - 1, 1)])[1])
    monkeypatch.setattr(C, "approve", lambda who: True)
    monkeypatch.setattr(Q, "approve", lambda who: True)
    Q.run_step("usecases", [], repo)
    out = (tmp_path / "qa/briefs/use-case-audit.md").read_text()
    assert len(seen) == 2 and "do not check out" in seen[1]  # one repair pass, because the first quote was not in the README
    assert "| Implemented and tested | 1 |" in out and "| Total | 2 |" in out and "bitcoin" not in out
    assert any(json.loads(x)["step"] == "usecases" for x in (tmp_path / "qa/briefs/approvals.log").read_text().splitlines())


def test_use_case_ids_count_as_requirements_so_scope_can_run_on_an_audit_without_a_ticket(tmp_path):
    assert Q.ac_ids("UC2 and UC10 and AC1") == ["AC1", "UC2", "UC10"]
    audit = "## Use cases\n| UC1 | a | b |\n| UC2 | c | d |\n"
    ok = "## Requirements-to-test map\n| UC1 | q | y | n |\n| UC2 | q | y | n |\n## Open questions\n| Q1 | x | lead | Assumption: as documented |\n## In scope\nx\n## Out of scope\ny\n"
    assert Q.check_scope(tmp_path, ok, None, audit) == ""
    assert "UC2" in Q.check_scope(tmp_path, ok.replace("| UC2 | q | y | n |\n", ""), None, audit)


def test_an_approved_audit_replaces_the_ticket_input_and_feeds_the_scope_step(web, monkeypatch, tmp_path):
    pid = new(web)
    web("POST", f"/api/projects/{pid}/settings", dict(run_agents=["qa"]))
    ticket = lambda: {i["key"]: i for a in web("GET", f"/api/projects/{pid}")[1]["inputs"]["agents"] for i in a["inputs"]}["ticket"]["status"]
    assert ticket() == "missing"
    p = app.load(pid)
    p["repo"] = str(tmp_path)
    with pytest.raises(ValueError, match="use-case audit"):
        app.step_args_rest(p, "qa", "scope", app.pdir(pid), [], [])
    real = app.steps_status
    monkeypatch.setattr(app, "steps_status", lambda q, agent: [dict(s, status="approved") if s["name"] == "usecases" else s for s in real(q, agent)])
    assert ticket() == "provided"
    args = app.step_args_rest(p, "qa", "scope", app.pdir(pid), [], [])
    assert args[0].endswith("qa/briefs/use-case-audit.md")
