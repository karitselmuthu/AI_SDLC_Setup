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
    assert U.add("arch", PW, agent="architect") == dict(name="arch", kind="agent", agent="architect", disabled=False, created=U.find("arch")["created"], must_change=False)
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


def test_only_a_hash_of_the_session_token_is_kept_and_it_survives_a_restart(team):
    tok = U.login("arch", PW)
    assert tok not in U.sessions_path().read_text() and oct(U.sessions_path().stat().st_mode & 0o777) == "0o600"
    U.SESSIONS.clear()  # a restart: the memory is gone, the file is not
    U._LOADED[0] = None
    assert U.session(tok)["name"] == "arch"


def test_sign_out_everywhere_ends_every_session_of_that_user_only(team):
    a1, a2, other = U.login("arch", PW), U.login("arch", PW), U.login("qa1", PW)
    U.logout_all("arch")
    assert U.session(a1) is None and U.session(a2) is None and U.session(other)["name"] == "qa1"


def test_an_admin_set_password_is_temporary_and_a_users_own_choice_is_not(team):
    assert U.add("temp1", PW, agent="qa", temporary=True)["must_change"] is True and U.find("arch")["must_change"] is False
    assert U.set_password("arch", "a fresh long password", temporary=True)["must_change"] is True
    assert U.change_password("arch", "a fresh long password", "my own long password")["must_change"] is False
    with pytest.raises(ValueError, match="current password is wrong"):
        U.change_password("arch", "not it at all!!", "another long password")
    with pytest.raises(ValueError, match="differs"):
        U.change_password("arch", "my own long password", "my own long password")
    with pytest.raises(ValueError, match="at least"):
        U.change_password("arch", "my own long password", "short")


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
    tok = U.login("root", PW)
    assert U.session(tok)
    assert web("POST", "/api/logout", {}, headers={"Cookie": f"sdlc_session={tok}"})[0] == 200 and U.session(tok) is None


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


# ---- Phase A: first administrator from the page, temporary passwords, operator token ------------------------------------------------------------------

def test_the_first_administrator_is_created_from_the_setup_endpoint_once_only(web):
    assert web("GET", "/api/me")[1]["auth"] is False
    st, me = web("POST", "/api/setup", dict(name="first", password=PW))
    assert st == 200 and me["user"]["label"] == "Administrator" and U.find("first")["kind"] == "admin" and U.find("first")["must_change"] is False
    st, body = web("POST", "/api/setup", dict(name="second", password=PW))
    assert st == 403 and "already exist" in body["error"] and U.find("second") is None
    assert web("POST", "/api/setup", dict(name="x", password="short"))[0] in (400, 403)


def test_setup_refuses_a_weak_password_and_leaves_the_page_open_for_a_retry(web):
    st, body = web("POST", "/api/setup", dict(name="first", password="short"))
    assert st == 400 and "at least" in body["error"] and not U.exists()


def test_a_user_with_a_temporary_password_can_only_change_it_until_they_do(web, team):
    root = cookie("root")
    assert web("POST", "/api/users", dict(name="newbie", password="temp password 123", kind="agent", agent="qa"), headers=root)[1]["must_change"] is True
    h = cookie("newbie", "temp password 123")
    st, body = web("GET", "/api/projects", headers=h)
    assert st == 403 and body["must_change"] is True
    assert web("GET", "/api/me", headers=h)[1]["user"]["must_change"] is True
    assert web("POST", "/api/password", dict(old="wrong password!!", new="newbie own password"), headers=h)[0] == 400
    assert web("POST", "/api/password", dict(old="temp password 123", new="newbie own password"), headers=h)[0] == 200
    assert U.find("newbie")["must_change"] is False
    assert web("GET", "/api/projects", headers=h)[0] == 401  # the old sessions ended; the page signs in again with the new password
    assert web("GET", "/api/projects", headers=cookie("newbie", "newbie own password"))[0] == 200


def test_an_admin_reset_makes_the_new_password_temporary_too(web, team):
    root = cookie("root")
    web("POST", "/api/users/arch/password", dict(password="reset by the admin 1"), headers=root)
    assert U.find("arch")["must_change"] is True
    assert web("GET", "/api/projects", headers=cookie("arch", "reset by the admin 1"))[0] == 403


def test_sign_out_everywhere_from_the_page(web, team):
    h1, h2 = cookie("arch"), cookie("arch")
    assert web("POST", "/api/logout-all", {}, headers=h1)[0] == 200
    assert web("GET", "/api/projects", headers=h1)[0] == 401 and web("GET", "/api/projects", headers=h2)[0] == 401


def test_the_operator_token_file_is_removed_once_users_exist_and_an_admin_issues_a_new_token(web, team, monkeypatch):
    f = app.operator_token_file()
    f.write_text(app.OPERATOR_TOKEN)
    app.retire_operator_token_file()
    assert not f.exists()
    monkeypatch.setenv("SDLC_OPERATOR_TOKEN_FILE", "1")
    f.write_text("kept")
    app.retire_operator_token_file()
    assert f.read_text() == "kept"  # the keep-the-file mode for local test drivers


def test_only_a_signed_in_administrator_can_issue_the_operator_token_and_the_old_one_stops_working(web, team):
    old = app.OPERATOR_TOKEN
    assert web("POST", "/api/operator-token", {}, headers=cookie("arch"))[0] == 403
    assert web("POST", "/api/operator-token", {}, token=False, headers={"X-Token": old})[0] == 403  # the operator token cannot issue itself
    st, body = web("POST", "/api/operator-token", {}, headers=cookie("root"))
    assert st == 200 and body["token"] != old and body["token"] == app.OPERATOR_TOKEN
    assert web("POST", "/api/projects", dict(name="Old token", description="The old operator token no longer works."), token=False, headers={"X-Token": old})[0] == 403
    assert web("POST", "/api/projects", dict(name="New token", description="The new operator token works as an administrator."), token=False, headers={"X-Token": body["token"]})[0] == 200


def test_creating_the_first_user_from_the_page_does_not_leave_the_token_file_behind(web):
    f = app.operator_token_file()
    f.write_text(app.OPERATOR_TOKEN)
    web("POST", "/api/setup", dict(name="first", password=PW))
    assert not f.exists()


def test_the_page_has_the_setup_change_password_and_token_screens():
    html = (app.ROOT / "web" / "index.html").read_text()
    for needle in ("/api/setup", "/api/password", "/api/logout-all", "/api/operator-token", 'id="pwForm"', "must_change"):
        assert needle in html, needle
