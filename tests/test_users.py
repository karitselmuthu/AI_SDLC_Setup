"""User kinds on the page: an administrator may do everything, an agent user may only answer the prompts of their own agent (web/users.py and web/app.py)."""
import http.client
import json
import os
import subprocess
import sys

import pytest

from test_web import app, new, wait, web  # noqa: F401  (the web fixture and helpers)
from test_web import view  # noqa: F401

U = app.users
PW = "correct horse battery"


def cookie(name, pw=PW):
    return {"Cookie": f"sdlc_session={U.login(name, pw)}"}


@pytest.fixture
def team():
    U.add("root", PW, admin=True)
    U.add("arch", PW, agent="architect")
    U.add("qa1", PW, agent="qa")


# ---- the store -----------------------------------------------------------------------------------------------------------------------------------

def test_a_user_is_an_admin_or_an_approver_for_one_known_agent():
    assert U.add("root", PW, admin=True)["kind"] == "admin"
    assert U.add("arch", PW, agent="architect") == dict(name="arch", kind="agent", agent="architect", disabled=False, created=U.find("arch")["created"])
    for kwargs, why in ((dict(admin=True, agent="qa"), "not both"), (dict(), "not neither"), (dict(agent="cook"), "agent must be one of")):
        with pytest.raises(ValueError, match=why):
            U.add("someone", PW, **kwargs)
    with pytest.raises(ValueError, match="already taken"):
        U.add("ROOT", PW, admin=True)
    with pytest.raises(ValueError, match="at least"):
        U.add("short", "tiny", admin=True)
    with pytest.raises(ValueError, match="user name"):
        U.add("bad name!", PW, admin=True)


def test_passwords_are_stored_only_as_salted_hashes_in_an_owner_only_file():
    U.add("root", PW, admin=True)
    U.add("root2", PW, admin=True)
    text = U.path().read_text()
    assert PW not in text and oct(U.path().stat().st_mode & 0o777) == "0o600"
    a, b = U.find("root"), U.find("root2")
    assert a["hash"] != b["hash"] and a["salt"] != b["salt"]  # the same password, different salts


def test_sign_in_needs_the_right_password_and_gives_the_same_answer_for_an_unknown_name(team):
    assert U.session(U.login("arch", PW))["name"] == "arch"
    for name, pw in (("arch", "wrong password!!"), ("nobody", PW)):
        with pytest.raises(ValueError, match="Wrong user name or password"):
            U.login(name, pw)


def test_five_wrong_attempts_lock_the_name_for_a_minute_even_for_the_right_password(team):
    for _ in range(U.LOCK_AFTER):
        with pytest.raises(ValueError):
            U.login("arch", "wrong password!!")
    with pytest.raises(ValueError, match="Too many"):
        U.login("arch", PW)


def test_a_disabled_user_cannot_sign_in_and_is_signed_out_at_once(team):
    tok = U.login("arch", PW)
    U.set_disabled("arch", True)
    assert U.session(tok) is None
    with pytest.raises(ValueError):
        U.login("arch", PW)
    U.set_disabled("arch", False)
    assert U.session(U.login("arch", PW))


def test_the_last_enabled_administrator_cannot_be_disabled(team):
    with pytest.raises(ValueError, match="last enabled administrator"):
        U.set_disabled("root", True)
    U.add("root2", PW, admin=True)
    U.set_disabled("root", True)


def test_a_new_password_ends_the_old_sessions(team):
    tok = U.login("arch", PW)
    U.set_password("arch", "another long password")
    assert U.session(tok) is None and U.session(U.login("arch", "another long password"))


def test_a_session_expires(team, monkeypatch):
    tok = U.login("arch", PW)
    monkeypatch.setattr(U.time, "time", lambda: 10 ** 12)
    assert U.session(tok) is None


def test_who_may_approve_what():
    admin, arch = dict(kind="admin"), dict(kind="agent", agent="architect")
    assert U.can_approve(admin, "release") and U.can_approve(arch, "architect") and not U.can_approve(arch, "qa") and not U.can_approve(None, "qa")


# ---- the page ----------------------------------------------------------------------------------------------------------------------------------

def test_with_no_users_the_page_is_in_its_open_mode_and_says_how_to_create_an_admin(web):
    st, me = web("GET", "/api/me")
    assert st == 200 and me["auth"] is False and "users.py add NAME --admin" in me["setup"]
    assert web("POST", "/api/projects", dict(name="Open mode", description="Nothing is signed in and everything works as before."))[0] == 200


def test_once_a_user_exists_every_api_call_needs_a_sign_in(web, team):
    assert web("GET", "/api/projects")[0] == 401 and web("GET", "/api/projects/x")[0] == 401
    assert web("POST", "/api/projects", dict(name="No session", description="This must be refused without a sign-in."))[0] == 401
    assert web("GET", "/api/me")[1] == dict(auth=True, user=None)
    assert web("GET", "/api/projects", headers=cookie("arch"))[0] == 200


def test_login_sets_an_http_only_cookie_and_logout_ends_it(web, team):
    st, me = web("POST", "/api/login", dict(username="root", password=PW))
    assert st == 200 and me["user"]["label"] == "Administrator" and "password" not in json.dumps(me) and "hash" not in json.dumps(me)
    assert web("POST", "/api/login", dict(username="root", password="bad password!!"))[0] == 401
    tok = next(iter(U.SESSIONS))
    assert web("POST", "/api/logout", {}, headers={"Cookie": f"sdlc_session={tok}"})[0] == 200 and tok not in U.SESSIONS


def test_the_login_response_carries_the_cookie_flags(team):
    import threading
    srv = app.make_server(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
        c.request("POST", "/api/login", json.dumps(dict(username="arch", password=PW)), {"Content-Type": "application/json", "X-Token": app.TOKEN})
        r = c.getresponse()
        r.read()
        flags = r.getheader("Set-Cookie")
        assert r.status == 200 and flags.startswith("sdlc_session=") and "HttpOnly" in flags and "SameSite=Strict" in flags and "Path=/" in flags
    finally:
        srv.shutdown()


def test_an_agent_user_cannot_create_run_change_or_manage_users(web, team):
    h = cookie("arch")
    assert web("POST", "/api/projects", dict(name="Not allowed", description="An approver may not create projects."), headers=h)[0] == 403
    for path in ("docs", "settings", "run", "run-everything", "stop", "skip", "rework"):
        st, body = web("POST", f"/api/projects/anything/{path}", {}, headers=h)
        assert st in (403, 404), (path, st)  # the project does not exist, but the permission is checked first for everything except answering
    assert web("GET", "/api/users", headers=h)[0] == 403 and web("POST", "/api/users", dict(name="x1", password=PW, kind="admin"), headers=h)[0] == 403


def test_an_admin_can_create_projects_and_manage_users_and_the_change_is_audited(web, team):
    h = cookie("root")
    assert new_as(web, h) == 200
    st, made = web("POST", "/api/users", dict(name="rel", password=PW, kind="agent", agent="release"), headers=h)
    assert st == 200 and made["agent"] == "release" and "hash" not in json.dumps(made)
    assert [u["name"] for u in web("GET", "/api/users", headers=h)[1]] == ["root", "arch", "qa1", "rel"]
    assert web("POST", "/api/users/rel/disable", {}, headers=h)[0] == 200 and U.find("rel")["disabled"] is True
    assert web("POST", "/api/users/rel/password", dict(password="a different long one"), headers=h)[0] == 200
    assert web("POST", "/api/users", dict(name="weak", password="x", kind="admin"), headers=h)[0] == 400


def new_as(web, h):
    return web("POST", "/api/projects", dict(name="Made by admin", description="An administrator creates projects."), headers=h)[0]


def test_an_agent_user_can_answer_only_the_prompts_of_their_own_agent(web, team):
    admin = cookie("root")
    st, p = web("POST", "/api/projects", dict(name="Approvals by agent", description="An architect approver and a QA approver, one prompt."), headers=admin)
    pid = p["id"]
    assert web("POST", f"/api/projects/{pid}/run", dict(agent="architect", step="qualify"), headers=admin)[0] == 200
    wait(lambda: (web("GET", f"/api/projects/{pid}", headers=admin)[1].get("run") or {}).get("state") == "awaiting")
    st, body = web("POST", f"/api/projects/{pid}/respond", dict(answer="y"), headers=cookie("qa1"))
    assert st == 403 and "its own agent" in body["error"]
    st, body = web("POST", f"/api/projects/{pid}/respond", dict(answer="y", approver="Forged Name"), headers=cookie("arch"))
    assert st == 200
    rows = [json.loads(x) for x in (app.PROJECTS / pid / "answers.log").read_text().splitlines()]
    assert rows[-1]["approver"] == "arch"  # the signed-in name, not the one typed
    assert json.loads((app.PROJECTS / pid / "approver.json").read_text())["name"] == "arch"


def test_an_admin_can_answer_any_prompt_and_the_operator_token_still_works_as_an_operator(web, team):
    admin = cookie("root")
    pid = web("POST", "/api/projects", dict(name="Admin approves", description="An administrator may approve any agent's prompt."), headers=admin)[1]["id"]
    web("POST", f"/api/projects/{pid}/run", dict(agent="architect", step="qualify"), headers=admin)
    wait(lambda: (web("GET", f"/api/projects/{pid}", headers=admin)[1].get("run") or {}).get("state") == "awaiting")
    st, _ = web("POST", f"/api/projects/{pid}/respond", dict(answer="y"), token=False, headers={"X-Token": app.OPERATOR_TOKEN})
    assert st == 200
    rows = [json.loads(x) for x in (app.PROJECTS / pid / "answers.log").read_text().splitlines()]
    assert rows[-1]["source"] == "operator" and "approver" not in rows[-1]


def test_the_page_has_a_sign_in_screen_and_hides_admin_controls_from_agent_users():
    html = (app.ROOT / "web" / "index.html").read_text()
    for needle in ('id="loginView"', "/api/login", "/api/logout", "/api/me", "agentuser", 'id="usersDlg"'):
        assert needle in html, needle


def test_the_command_line_creates_users_and_lists_them(tmp_path):
    f = tmp_path / "u.json"
    env = dict(os.environ, SDLC_USERS_FILE=str(f))
    code = "import sys, getpass, runpy; getpass.getpass = lambda p='': 'a long enough password'; sys.argv = ['web/users.py'] + sys.argv[1:]; runpy.run_path('web/users.py', run_name='__main__')"
    for args in (["add", "boss", "--admin"], ["add", "arch1", "--agent", "architect"]):
        r = subprocess.run([sys.executable, "-c", code, *args], capture_output=True, text=True, env=env, cwd=app.ROOT, stdin=subprocess.DEVNULL)
        assert r.returncode == 0, r.stderr
    out = subprocess.run([sys.executable, str(app.ROOT / "web" / "users.py"), "list"], capture_output=True, text=True, env=env).stdout
    assert "boss" in out and "Administrator" in out and "architect approver" in out and "a long enough password" not in f.read_text()
