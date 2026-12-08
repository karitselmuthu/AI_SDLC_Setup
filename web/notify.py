"""Email notices that a decision is waiting. Settings come from the environment only (never a file in the repository):

    SDLC_SMTP_HOST  SDLC_SMTP_PORT (587, STARTTLS; 465 means SSL)  SDLC_SMTP_USER  SDLC_SMTP_PASSWORD  SDLC_MAIL_FROM (default: the user)
    SDLC_NOTIFY_TO   comma-separated fallback addresses, used when no matching user has an email address
    SDLC_AUTO_APPROVE=notify   after the approval mail is sent the run goes on as if approved (recorded as "auto", never as a person; never for promote or remediate)
    SDLC_PAGE_URL    the link put in the mail (default http://127.0.0.1:8765/)    SDLC_NOTIFY_THROTTLE  seconds between equal notices (default 1800)

Only approval requests are mailed (a blocked draft cannot be approved, so it is not). A notice names the project, the agent, the step and the role, and links to the page. It never carries document text, feedback or answers. Sending runs in a
background thread and a failure is only written to the audit log; it never holds up a run. Without SDLC_SMTP_HOST nothing is sent.
"""
import os
import pathlib
import smtplib
import sys
import ssl
import threading
import time
from email.message import EmailMessage

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from sdlc import audit  # noqa: E402
import users  # noqa: E402

SENT = {}  # (project, agent, step, role, kind) -> time of the last notice
LOCK = threading.Lock()


def configured():
    return bool(os.environ.get("SDLC_SMTP_HOST"))


def auto_after_notice():
    """SDLC_AUTO_APPROVE=notify: the run goes on as if approved once the approval email is sent (the page records it as an automatic approval, not a person's)."""
    return os.environ.get("SDLC_AUTO_APPROVE") == "notify"


def recipients(pid, agent, role, blocked=False):
    """An approval prompt goes to the approvers who may answer it in this project. Users without an address are skipped; if nobody is left, SDLC_NOTIFY_TO is used."""
    got = [u for u in users.load() if u["kind"] == "agent" and users.can_approve(u, agent, role) and users.can_see(u, pid)]
    got += [d for u in got for d in users.delegates_of(u)]  # whoever holds an active delegation from them is told too
    mail = sorted({u["email"] for u in got if u.get("email") and not u.get("disabled")})
    return mail or [x.strip() for x in os.environ.get("SDLC_NOTIFY_TO", "").split(",") if x.strip()]


def message(project, agent, step, role, blocked, to):
    m = EmailMessage()
    m["From"] = os.environ.get("SDLC_MAIL_FROM") or os.environ.get("SDLC_SMTP_USER", "sdlc@localhost")
    m["To"] = ", ".join(to)
    what = "A draft is blocked: its checks are not met" if blocked else f"Approval needed: {users.short(role)}"
    m["Subject"] = f"[SDLC] {what} - {project}, {agent} {step}"
    m.set_content(f"{what}.\n\nProject: {project}\nAgent: {agent}\nStep: {step}\n" + ("" if blocked else f"Role: {users.short(role)}\n")
                  + f"\nOpen the page: {os.environ.get('SDLC_PAGE_URL', 'http://127.0.0.1:8765/')}\n\nThis message has no document text. Read the draft on the page.\n")
    return m


def send(m):
    host, port = os.environ["SDLC_SMTP_HOST"], int(os.environ.get("SDLC_SMTP_PORT", "587"))
    user, pw = os.environ.get("SDLC_SMTP_USER"), os.environ.get("SDLC_SMTP_PASSWORD")
    if port == 465:
        s = smtplib.SMTP_SSL(host, port, timeout=20, context=ssl.create_default_context())
    else:
        s = smtplib.SMTP(host, port, timeout=20)
        if os.environ.get("SDLC_SMTP_TLS", "1") != "0":
            s.starttls(context=ssl.create_default_context())
    with s:
        if user and pw:
            s.login(user, pw)
        s.send_message(m)


def waiting(pid, project, agent, step, role, wait=False):
    """Tell the people who can answer. Equal notices are throttled; returns the thread (for tests) or None."""
    if not configured():
        return None
    blocked = role.startswith("BLOCKED")
    if blocked:
        return None  # a blocked draft cannot be approved, so there is nothing to approve by mail
    key = (pid, agent, step, "blocked" if blocked else users.short(role), blocked)
    with LOCK:
        if time.time() - SENT.get(key, 0) < float(os.environ.get("SDLC_NOTIFY_THROTTLE", "1800")):
            return None
        SENT[key] = time.time()

    def work():
        to = recipients(pid, agent, role, blocked)
        if not to:
            return
        try:
            send(message(project, agent, step, role, blocked, to))
            audit.log("notify", "system", "email", f"{agent}:{step}", f"{'blocked' if blocked else users.short(role)} to {len(to)} recipient(s)")
        except Exception as e:  # never hold up a run
            audit.log("notify", "system", "email failed", f"{agent}:{step}", f"{type(e).__name__}: {str(e)[:150]}")
    t = threading.Thread(target=work, daemon=True)
    t.start()
    if wait:
        t.join()
    return t


def check():
    """What is set, without showing the password."""
    keys = ("SDLC_SMTP_HOST", "SDLC_SMTP_PORT", "SDLC_SMTP_USER", "SDLC_SMTP_PASSWORD", "SDLC_MAIL_FROM", "SDLC_NOTIFY_TO", "SDLC_PAGE_URL", "SDLC_AUTO_APPROVE")
    rows = [f"{k:20s} {'(set)' if k.endswith('PASSWORD') and os.environ.get(k) else os.environ.get(k) or '-'}" for k in keys]
    return "\n".join(rows + ["", "Mail will be sent." if configured() else "SDLC_SMTP_HOST is not set: nothing will be sent.",
                           "Runs go on as if approved after the mail." if auto_after_notice() else "Runs wait for a person to approve."])


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["check"]:
        print(check())
    elif a[:1] == ["test"] and len(a) == 2 and configured():
        send(message("Test project", "architect", "qualify", "Lead solution architect (test)", False, [a[1]]))
        print(f"Test mail sent to {a[1]}.")
    else:
        print("Usage: python3 web/notify.py check | test ADDRESS   (settings are read from the environment; see the top of this file)")
        sys.exit(2)
