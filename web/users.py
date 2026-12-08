"""User accounts for the page: one kind of administrator, and approvers tied to a single agent.

    python3 web/users.py add NAME --admin          create an administrator (asks for the password)
    python3 web/users.py add NAME --agent architect  create an approver for one agent (triage architect coder qa review release sre)
    python3 web/users.py list | disable NAME | enable NAME | passwd NAME

Kinds: an **admin** may do everything on the page, including managing users. An **agent** user may only approve or send back the prompts of their own agent.
Passwords are kept only as salted scrypt hashes in web/users.json (owner-only, not pushed). While no user exists the page runs in its older open mode and says so;
as soon as one exists, every request needs a signed-in session.
"""
import getpass
import hashlib
import hmac
import json
import os
import pathlib
import re
import secrets
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent
AGENTS = ("triage", "architect", "coder", "qa", "review", "release", "sre")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{1,39}")
MIN_PASSWORD = 10
SESSION_SECONDS = 12 * 3600
LOCK_AFTER, LOCK_SECONDS = 5, 60  # failed sign-ins in a row, then the name is locked for a minute
SESSIONS = {}  # sha256(token) -> (name, expiry); kept in sessions.json beside the users file so a restart does not sign everyone out
_LOADED = [None]  # the sessions file the dictionary was last read from
FAILS = {}  # lower-cased name -> (count, locked until)
_DUMMY = secrets.token_bytes(16)


def path():
    return pathlib.Path(os.environ.get("SDLC_USERS_FILE") or ROOT / "users.json")


def load():
    try:
        return json.loads(path().read_text()).get("users", [])
    except (OSError, ValueError):
        return []


def save(users):
    p = path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(users=users), indent=1))
    tmp.chmod(0o600)
    tmp.replace(p)


def sessions_path():
    return path().with_name(path().stem + "-sessions.json")


def _sessions():
    """The session table, read from its file the first time the users file in use changes (tests use their own file)."""
    p = sessions_path()
    if _LOADED[0] != p:
        _LOADED[0] = p
        SESSIONS.clear()
        try:
            SESSIONS.update({k: (v[0], float(v[1])) for k, v in json.loads(p.read_text()).items()})
        except (OSError, ValueError, TypeError, IndexError):
            pass
    return SESSIONS


def _save_sessions():
    p = sessions_path()
    now = time.time()
    live = {k: v for k, v in _sessions().items() if v[1] > now}
    SESSIONS.clear()
    SESSIONS.update(live)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(live))
    tmp.chmod(0o600)
    tmp.replace(p)


def _key(token):
    return hashlib.sha256((token or "").encode()).hexdigest()  # only a hash of the token is kept on disk


def exists():
    """True once at least one user has been created: from then on the page needs a sign-in."""
    return bool(load())


def _hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32).hex()


def find(name):
    return next((u for u in load() if u["name"].lower() == (name or "").lower()), None)


def public(u):
    return dict(name=u["name"], kind=u["kind"], agent=u.get("agent"), disabled=bool(u.get("disabled")), created=u.get("created", ""), must_change=bool(u.get("must_change")))


def label(u):
    return "Administrator" if u["kind"] == "admin" else f"{u['agent']} approver"


def check_password(password):
    if len(password or "") < MIN_PASSWORD:
        raise ValueError(f"The password must be at least {MIN_PASSWORD} characters.")


def add(name, password, admin=False, agent=None, temporary=False):
    """`temporary` is for a password an administrator chose for someone else: the person must change it when they first sign in."""
    if not NAME.fullmatch(name or ""):
        raise ValueError("A user name is 2 to 40 letters, digits, dots, dashes or underscores, starting with a letter or digit.")
    if admin == bool(agent):
        raise ValueError("A user is either an administrator or an approver for one agent, not both and not neither.")
    if agent and agent not in AGENTS:
        raise ValueError("The agent must be one of: " + ", ".join(AGENTS) + ".")
    check_password(password)
    users = load()
    if find(name):
        raise ValueError("That user name is already taken.")
    salt = secrets.token_bytes(16)
    users.append(dict(name=name, kind="admin" if admin else "agent", agent=None if admin else agent, salt=salt.hex(), hash=_hash(password, salt), disabled=False,
                      created=time.strftime("%Y-%m-%dT%H:%M:%S"), must_change=bool(temporary)))
    save(users)
    return public(users[-1])


def _admins_left(users, skip):
    return [u for u in users if u["kind"] == "admin" and not u.get("disabled") and u["name"] != skip]


def set_disabled(name, disabled):
    users = load()
    u = next((x for x in users if x["name"].lower() == name.lower()), None)
    if not u:
        raise ValueError("No such user.")
    if disabled and u["kind"] == "admin" and not _admins_left(users, u["name"]):
        raise ValueError("The last enabled administrator cannot be disabled.")
    u["disabled"] = bool(disabled)
    save(users)
    if disabled:
        logout_all(u["name"])  # a disabled user is signed out at once
    return public(u)


def set_password(name, password, temporary=False):
    """A new password. An administrator setting one for someone else passes temporary=True: the person must change it at their next sign-in."""
    check_password(password)
    users = load()
    u = next((x for x in users if x["name"].lower() == name.lower()), None)
    if not u:
        raise ValueError("No such user.")
    salt = secrets.token_bytes(16)
    u["salt"], u["hash"], u["must_change"] = salt.hex(), _hash(password, salt), bool(temporary)
    save(users)
    logout_all(u["name"])  # the old password's sessions end
    return public(u)


def change_password(name, old, new):
    """A person changing their own password: the old one must be right, the new one must differ, and every session of theirs ends (the caller signs in again)."""
    u = find(name)
    if not u or not hmac.compare_digest(_hash(old or "", bytes.fromhex(u["salt"])), u["hash"]):
        raise ValueError("The current password is wrong.")
    if old == new:
        raise ValueError("Choose a new password that differs from the current one.")
    return set_password(u["name"], new, temporary=False)


def logout_all(name):
    """End every session of this user, on every browser."""
    sess = _sessions()
    for k in [k for k, (n, _) in sess.items() if n == name]:
        sess.pop(k, None)
    _save_sessions()


def login(name, password):
    """A session token for a correct name and password, else a ValueError. Wrong attempts are counted per name; the same message is given for an unknown name."""
    key = (name or "").lower()
    count, until = FAILS.get(key, (0, 0))
    if until > time.time():
        raise ValueError("Too many wrong attempts. Wait a minute and try again.")
    u = find(name)
    ok = hmac.compare_digest(_hash(password or "", bytes.fromhex(u["salt"]) if u else _DUMMY), u["hash"] if u else "0" * 64)  # the work is done even for an unknown name
    if not (u and ok) or u.get("disabled"):
        count += 1
        FAILS[key] = (count, time.time() + LOCK_SECONDS if count >= LOCK_AFTER else 0)
        raise ValueError("Wrong user name or password.")
    FAILS.pop(key, None)
    token = secrets.token_urlsafe(32)
    _sessions()[_key(token)] = (u["name"], time.time() + SESSION_SECONDS)
    _save_sessions()
    return token


def session(token):
    """The signed-in user for a session token, or None (unknown, expired, or the user was disabled or removed)."""
    s = _sessions().get(_key(token)) if token else None
    if not s:
        return None
    if s[1] < time.time():
        _sessions().pop(_key(token), None)
        _save_sessions()
        return None
    u = find(s[0])
    return u if u and not u.get("disabled") else None


def logout(token):
    _sessions().pop(_key(token), None)
    _save_sessions()


def can_approve(u, run_agent):
    """May this user answer a prompt of this agent? Administrators any; an agent user only their own agent."""
    return bool(u) and (u["kind"] == "admin" or u.get("agent") == run_agent)


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if not a or a[0] not in ("add", "list", "disable", "enable", "passwd"):
        sys.exit(__doc__)
    cmd = a.pop(0)
    try:
        if cmd == "list":
            for u in load():
                print(f"{u['name']:20s} {label(u):22s} {'disabled' if u.get('disabled') else 'enabled'}")
            return
        name = a.pop(0) if a else sys.exit("Give the user name.")
        if cmd in ("disable", "enable"):
            print(set_disabled(name, cmd == "disable"))
            return
        pw = getpass.getpass("Password: ")
        if pw != getpass.getpass("Again: "):
            sys.exit("The two passwords differ.")
        if cmd == "passwd":
            print(set_password(name, pw))
        else:
            agent = a[a.index("--agent") + 1] if "--agent" in a else None
            print(add(name, pw, "--admin" in a, agent))
    except ValueError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
