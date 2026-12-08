"""Delegation and backup approvers (web/users.py, web/app.py): limited in time, never more than the delegator has, recorded as '<delegate> for <delegator>'."""
import json
import time

import pytest

from sdlc import core
from test_users import U, PW, cookie  # noqa: F401
from test_users import web  # noqa: F401
from test_web import wait
from web import app, notify as N

SOON = time.strftime("%Y-%m-%d", time.localtime(time.time() + 3 * 86400))


@pytest.fixture
def pair():
    U.add("root", PW, admin=True)
    U.add("alice", PW, agent="architect", roles=["Lead solution architect"], projects=["p1"], email="alice@example.test")
    U.add("bob", PW, agent="architect", roles=["Legal reviewer"], projects=["p2"], email="bob@example.test")
    U.add("cara", PW, agent="qa")
    U.add("eye", PW, viewer=True)


def test_a_delegation_needs_an_enabled_approver_to_an_enabled_other_approver_with_a_short_end_date_and_a_reason(pair):
    row = U.delegate("alice", "bob", SOON, "on leave", "alice")
    assert row["frm"] == "alice" and row["to"] == "bob" and row["revoked"] is False and len(row["id"]) == 8
    for args, why in (
        (("root", "bob", SOON, "x"), "Only an enabled approver can delegate"), (("alice", "eye", SOON, "x"), "must be an enabled approver"),
        (("alice", "root", SOON, "x"), "already approve everything"), (("alice", "alice", SOON, "x"), "someone else"), (("alice", "cara", "soon", "x"), "YYYY-MM-DD"),
        (("alice", "cara", "2020-01-01", "x"), "end date must be"), (("alice", "cara", "2999-01-01", "x"), "end date must be"), (("alice", "cara", SOON, "  "), "Say why"),
        (("alice", "ghost", SOON, "x"), "must be an enabled approver")):
        with pytest.raises(ValueError, match=why):
            U.delegate(*args, "alice")
    with pytest.raises(ValueError, match="already active"):
        U.delegate("alice", "bob", SOON, "again", "alice")


def test_the_delegate_gets_exactly_what_the_delegator_has_and_no_more(pair):
    assert U.basis(U.find("bob"), "architect", "Lead solution architect", "p1") is None
    U.delegate("alice", "bob", SOON, "on leave", "alice")
    bob = U.find("bob")
    assert U.basis(bob, "architect", "Lead solution architect (the design)", "p1") == "alice"  # alice's role in alice's project
    assert U.basis(bob, "architect", "Legal reviewer", "p2") == ""  # his own right needs no delegation
    assert U.basis(bob, "architect", "Lead solution architect", "p2") is None and U.basis(bob, "architect", "Account lead", "p1") is None  # not alice's project / not alice's role
    assert U.basis(bob, "coder", "Tech lead", "p1") is None
    assert U.can_see(bob, "p1") and U.can_see(bob, "p2") and not U.can_see(bob, "p3")


def test_it_is_not_passed_on_expires_and_can_be_revoked(pair, monkeypatch):
    d = U.delegate("alice", "bob", SOON, "on leave", "alice")
    U.delegate("bob", "cara", SOON, "also away", "bob")
    cara = U.find("cara")
    assert U.basis(cara, "architect", "Lead solution architect", "p1") is None and U.delegators(cara)[0]["name"] == "bob"  # bob's own delegation only, not alice's through bob
    U.revoke(d["id"], "alice")
    assert U.basis(U.find("bob"), "architect", "Lead solution architect", "p1") is None
    d2 = U.delegate("alice", "cara", SOON, "second", "alice")
    monkeypatch.setattr(U, "today", lambda: "2999-01-01")
    assert not U.is_active(d2) and U.basis(U.find("cara"), "architect", "Lead solution architect", "p1") is None
    with pytest.raises(KeyError):
        U.revoke("deadbeef", "x")


def test_a_disabled_delegator_or_delegate_gives_nothing(pair):
    U.delegate("alice", "bob", SOON, "on leave", "alice")
    U.set_disabled("alice", True)
    assert U.basis(U.find("bob"), "architect", "Lead solution architect", "p1") is None
    U.set_disabled("alice", False)
    U.set_disabled("bob", True)
    assert U.delegates_of(U.find("alice")) == []


def test_delegations_survive_saving_users_and_the_file_stays_owner_only(pair):
    U.delegate("alice", "bob", SOON, "on leave", "alice")
    U.set_disabled("cara", True)  # rewrites the users
    assert len(U.delegations()) == 1 and oct(U.path().stat().st_mode & 0o777) == "0o600"


def test_the_notice_goes_to_the_delegate_too(pair, monkeypatch):
    monkeypatch.delenv("SDLC_NOTIFY_TO", raising=False)
    assert N.recipients("p1", "architect", "Lead solution architect (x)") == ["alice@example.test"]
    U.delegate("alice", "bob", SOON, "on leave", "alice")
    assert N.recipients("p1", "architect", "Lead solution architect (x)") == ["alice@example.test", "bob@example.test"]


def test_separation_of_duties_counts_a_delegate_and_the_delegator_as_one_person(monkeypatch):
    import pathlib
    monkeypatch.setenv("SDLC_SEPARATION", "1")
    monkeypatch.setattr(core, "MAX_DUTY_CONFLICTS", 1)
    answers = iter(["alice", "bob for alice"])

    def ask(label):
        core.LAST["actor"] = next(answers)
        return True
    done = []
    assert core.sign("design", pathlib.Path("x"), ["Lead solution architect", "Legal reviewer"], lambda role, actor: done.append((role, actor)), ask) is False
    assert done == [("Lead solution architect", "alice")]  # "bob for alice" was refused for the second role


def _waiting(web, root, project):
    web("POST", f"/api/projects/{project}/run", dict(agent="architect", step="qualify"), headers=root)
    wait(lambda: (web("GET", f"/api/projects/{project}", headers=root)[1].get("run") or {}).get("state") == "awaiting")
    return app.MANAGER.current(project).pending["role"]


def test_a_delegate_can_answer_through_the_page_and_the_record_names_both(web, pair):
    root = cookie("root")
    pid = web("POST", "/api/projects", dict(name="Delegated approval", description="Alice is away, Bob answers."), headers=root)[1]["id"]
    role = _waiting(web, root, pid)
    U.set_access("alice", roles=[U.short(role)], projects=[pid])
    U.set_access("bob", roles=["Legal reviewer"], projects=["other"])
    h = cookie("bob")
    assert web("GET", f"/api/projects/{pid}", headers=h)[0] == 404 and web("POST", f"/api/projects/{pid}/respond", dict(answer="y"), headers=h)[0] == 404
    st, d = web("POST", "/api/delegations", dict(to="bob", until=SOON, reason="on leave"), headers=cookie("alice"))
    assert st == 200 and d["frm"] == "alice"
    assert web("GET", f"/api/projects/{pid}", headers=h)[0] == 200
    assert web("POST", f"/api/projects/{pid}/respond", dict(answer="y", approver="Forged"), headers=h)[0] == 200
    rows = [json.loads(x) for x in (app.PROJECTS / pid / "answers.log").read_text().splitlines()]
    assert rows[-1]["approver"] == "bob for alice"
    assert "bob for alice" in (app.PROJECTS / pid / "audit.jsonl").read_text()


def test_after_a_revocation_or_for_someone_else_the_delegate_is_refused(web, pair):
    root = cookie("root")
    pid = web("POST", "/api/projects", dict(name="Revoked delegation", description="Delegation revoked first."), headers=root)[1]["id"]
    role = _waiting(web, root, pid)
    U.set_access("alice", roles=[U.short(role)], projects=[pid])
    U.set_access("bob", roles=["Legal reviewer"], projects=[pid])
    d = web("POST", "/api/delegations", dict(to="bob", until=SOON, reason="on leave"), headers=cookie("alice"))[1]
    assert web("POST", f"/api/delegations/{d['id']}/revoke", {}, headers=cookie("cara"))[0] == 403
    assert web("POST", f"/api/delegations/{d['id']}/revoke", {}, headers=cookie("bob"))[0] == 200  # the delegate may decline it
    st, body = web("POST", f"/api/projects/{pid}/respond", dict(answer="y"), headers=cookie("bob"))
    assert st == 403 and "cannot answer" in body["error"]
    assert web("POST", f"/api/projects/{pid}/respond", dict(answer="y"), headers=cookie("alice"))[0] == 200


def test_who_may_create_and_see_delegations(web, pair):
    root, alice = cookie("root"), cookie("alice")
    st, d = web("POST", "/api/delegations", dict(to="cara", until=SOON, reason="mine", **{"from": "bob"}), headers=alice)
    assert st == 200 and d["frm"] == "alice"  # an approver can only delegate their own; the `from` they typed is ignored
    st, d2 = web("POST", "/api/delegations", dict(to="cara", until=SOON, reason="backup", **{"from": "bob"}), headers=root)
    assert st == 200 and d2["frm"] == "bob" and d2["by"] == "root"  # an administrator arranges a backup for someone
    assert web("POST", "/api/delegations", dict(to="cara", until=SOON, reason="x"), headers=cookie("eye"))[0] in (400, 403)
    assert len(web("GET", "/api/delegations", headers=root)[1]) == 2
    assert [x["to"] for x in web("GET", "/api/delegations", headers=alice)[1]] == ["cara"]
    assert [x["frm"] for x in web("GET", "/api/delegations", headers=cookie("bob"))[1]] == ["bob"] and web("GET", "/api/delegations", headers=cookie("eye"))[1] == []
    assert "bob" not in [x["name"] for x in web("GET", "/api/delegates", headers=cookie("bob"))[1]] and "cara" in [x["name"] for x in web("GET", "/api/delegates", headers=cookie("bob"))[1]]
    audit_text = core.audit.path().read_text()
    assert "delegate" in audit_text and "alice to cara" in audit_text


def test_the_page_has_a_delegation_dialog():
    html = (app.ROOT / "web" / "index.html").read_text()
    for needle in ('id="delegDlg"', "/api/delegations", "/api/delegates", "acting_for"):
        assert needle in html, needle
