"""Email notices (web/notify.py) against a tiny SMTP server on this computer: who is told, what is in the mail, throttling, and that a failure never stops a run."""
import socketserver
import threading

import pytest

from test_users import U, PW  # noqa: F401
from test_web import web  # noqa: F401
from web import app, notify as N

MAILS = []


class Smtp(socketserver.StreamRequestHandler):
    def handle(self):
        w = lambda t: (self.wfile.write(t.encode() + b"\r\n"), self.wfile.flush())
        w("220 test")
        data = False
        body, rcpt = [], []
        for raw in self.rfile:
            line = raw.decode().rstrip("\r\n")
            if data:
                if line == ".":
                    MAILS.append(dict(rcpt=rcpt, text="\n".join(body)))
                    data = False
                    w("250 ok")
                else:
                    body.append(line)
                continue
            c = line.upper()
            if c.startswith("EHLO") or c.startswith("HELO"):
                w("250 test")
            elif c.startswith("RCPT"):
                rcpt.append(line.split(":", 1)[1].strip(" <>"))
                w("250 ok")
            elif c == "DATA":
                data = True
                w("354 go")
            elif c == "QUIT":
                w("221 bye")
                return
            else:
                w("250 ok")


@pytest.fixture
def smtp(monkeypatch):
    MAILS.clear()
    N.SENT.clear()
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Smtp)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    for k, v in dict(SDLC_SMTP_HOST="127.0.0.1", SDLC_SMTP_PORT=str(srv.server_address[1]), SDLC_SMTP_TLS="0", SDLC_MAIL_FROM="sdlc@example.test", SDLC_PAGE_URL="http://page.test/").items():
        monkeypatch.setenv(k, v)
    yield
    srv.shutdown()


def test_nothing_is_sent_without_smtp_settings(monkeypatch):
    monkeypatch.delenv("SDLC_SMTP_HOST", raising=False)
    assert N.waiting("p", "Proj", "architect", "qualify", "Legal reviewer (x)") is None and not MAILS


def test_an_approval_prompt_goes_to_the_matching_approvers_with_an_address_and_carries_no_document_text(smtp):
    U.add("root", PW, admin=True, email="root@example.test")
    U.add("legal", PW, agent="architect", roles=["Legal reviewer"], email="legal@example.test")
    U.add("lead", PW, agent="architect", roles=["Lead solution architect"], email="lead@example.test")
    U.add("noaddr", PW, agent="architect")
    N.waiting("p", "Proj", "architect", "qualify", "Legal reviewer (contracts)", wait=True).join()
    assert [m["rcpt"] for m in MAILS] == [["legal@example.test"]]
    t = MAILS[0]["text"]
    assert "Subject: [SDLC] Approval needed: Legal reviewer - Proj, architect qualify" in t and "http://page.test/" in t and "contracts" not in t


def test_a_blocked_draft_is_not_mailed_because_it_cannot_be_approved(smtp):
    U.add("root", PW, admin=True, email="root@example.test")
    assert N.waiting("p", "Proj", "coder", "plan", "BLOCKED: checks not met (x)", wait=True) is None and not MAILS


def test_the_check_command_shows_settings_but_not_the_password(monkeypatch):
    monkeypatch.setenv("SDLC_SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("SDLC_SMTP_PASSWORD", "hunter2-secret")
    monkeypatch.setenv("SDLC_AUTO_APPROVE", "notify")
    out = N.check()
    assert "smtp.example.test" in out and "hunter2-secret" not in out and "(set)" in out and "as if approved" in out


def test_the_fallback_address_is_used_when_nobody_matching_has_one(smtp, monkeypatch):
    monkeypatch.setenv("SDLC_NOTIFY_TO", "fallback@example.test")
    U.add("root", PW, admin=True)
    N.waiting("p", "Proj", "qa", "scope", "QA lead (x)", wait=True)
    assert MAILS[0]["rcpt"] == ["fallback@example.test"]


def test_equal_notices_are_throttled_but_other_roles_are_not(smtp, monkeypatch):
    monkeypatch.setenv("SDLC_NOTIFY_TO", "a@example.test")
    assert N.waiting("p", "Proj", "qa", "scope", "QA lead (x)", wait=True)
    assert N.waiting("p", "Proj", "qa", "scope", "QA lead (y)") is None
    assert N.waiting("p", "Proj", "qa", "scope", "Developer (x)", wait=True)
    assert len(MAILS) == 2


def test_a_failed_send_is_audited_and_does_not_raise(monkeypatch):
    N.SENT.clear()
    monkeypatch.setenv("SDLC_SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("SDLC_SMTP_PORT", "1")
    monkeypatch.setenv("SDLC_NOTIFY_TO", "a@example.test")
    N.waiting("p", "Proj", "qa", "scope", "QA lead (x)", wait=True)
    assert "email failed" in __import__("sdlc.audit", fromlist=["x"]).path().read_text()


def test_an_email_address_is_checked_and_shown_to_the_admin():
    with pytest.raises(ValueError, match="email"):
        U.add("bad", PW, agent="qa", email="nope")
    assert U.add("ok", PW, agent="qa", email="a@b.co")["email"] == "a@b.co"


def test_with_auto_approve_the_run_goes_on_after_the_notice_and_is_recorded_as_auto(web, monkeypatch):
    import json
    from test_web import new, wait
    monkeypatch.setenv("SDLC_AUTO_APPROVE", "notify")
    pid = new(web)
    assert web("POST", f"/api/projects/{pid}/run", dict(agent="architect", step="qualify"))[0] == 200
    wait(lambda: (web("GET", f"/api/projects/{pid}")[1].get("run") or {}).get("state") == "done", 15)
    rows = [json.loads(x) for x in (app.PROJECTS / pid / "answers.log").read_text().splitlines()]
    assert rows and all(r["source"] == "auto" and r["approver"].startswith("auto: ") and r["answer"] == "y" for r in rows)


def test_without_the_switch_the_run_waits_for_a_person(web, monkeypatch):
    from test_web import new, wait
    monkeypatch.delenv("SDLC_AUTO_APPROVE", raising=False)
    pid = new(web)
    web("POST", f"/api/projects/{pid}/run", dict(agent="architect", step="qualify"))
    wait(lambda: (web("GET", f"/api/projects/{pid}")[1].get("run") or {}).get("state") == "awaiting")
    assert not (app.PROJECTS / pid / "answers.log").exists()


def test_a_promotion_is_never_answered_automatically(monkeypatch):
    monkeypatch.setenv("SDLC_AUTO_APPROVE", "notify")
    assert ("release", "promote") in app.NEVER_AUTO and ("sre", "remediate") in app.NEVER_AUTO
