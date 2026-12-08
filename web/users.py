"""User accounts for the page: one kind of administrator, and approvers tied to a single agent.

    python3 web/users.py add NAME --admin          create an administrator (asks for the password)
    python3 web/users.py add NAME --agent architect  create an approver for one agent (triage architect coder qa review release sre)
        optional: --roles "Lead solution architect,Account lead"   only those roles of the agent      --projects id1,id2   only those projects
    python3 web/users.py add NAME --viewer          create a read-only user (optional --projects)
    python3 web/users.py access NAME [--roles A,B] [--projects p1,p2]   change what an existing user may reach ("all" clears a restriction)
    python3 web/users.py list | disable NAME | enable NAME | passwd NAME

Kinds: an **admin** may do everything on the page, including managing users. An **agent** user may only approve or send back the prompts of their own agent, optionally only for
named roles of it, and optionally only in named projects. A **viewer** may read, in all projects or only named ones, and approve nothing.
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
ROLES = {}  # agent -> the role names its steps ask for; the page fills this in so roles can be checked when a user is created


def short(role):
    """The role name without its explanation: 'Lead solution architect (technical correctness, ...)' -> 'Lead solution architect'."""
    return (role or "").split(" (")[0].strip()


def path():
    return pathlib.Path(os.environ.get("SDLC_USERS_FILE") or ROOT / "users.json")


def _read():
    try:
        d = json.loads(path().read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(d):
    p = path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1))
    tmp.chmod(0o600)
    tmp.replace(p)


def load():
    return _read().get("users", [])


def save(users):
    d = _read()
    d["users"] = users  # the delegations in the same file are kept
    _write(d)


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
    return dict(name=u["name"], kind=u["kind"], agent=u.get("agent"), disabled=bool(u.get("disabled")), created=u.get("created", ""), must_change=bool(u.get("must_change")),
                roles=u.get("roles"), projects=u.get("projects"), email=u.get("email"), acting_for=[d["name"] for d in delegators(u)])


def label(u):
    if u["kind"] == "admin":
        return "Administrator"
    where = "" if u.get("projects") is None else f", {len(u['projects'])} project{'s' if len(u['projects']) != 1 else ''}"
    if u["kind"] == "viewer":
        return f"Viewer{where}"
    roles = f" ({', '.join(u['roles'])})" if u.get("roles") else ""
    return f"{u['agent']} approver{roles}{where}"


def _clean_access(agent, roles, projects):
    """Validated role and project lists: None means no restriction. Roles belong to the agent; project ids are checked by the caller that knows the projects."""
    if roles is not None:
        if not agent:
            raise ValueError("Roles can only be given to an approver for one agent.")
        roles = [short(r) for r in roles if short(r)]
        known = ROLES.get(agent)
        bad = [r for r in roles if known is not None and r not in known]
        if bad:
            raise ValueError(f"Not a role of the {agent} agent: {', '.join(bad)}. Its roles are: {', '.join(sorted(known))}.")
        roles = sorted(set(roles)) or None
    if projects is not None:
        if not isinstance(projects, list) or any(not isinstance(x, str) or not x for x in projects):
            raise ValueError("Projects must be a list of project ids.")
        projects = sorted(set(projects))
    return roles, projects


def check_password(password):
    if len(password or "") < MIN_PASSWORD:
        raise ValueError(f"The password must be at least {MIN_PASSWORD} characters.")


def add(name, password, admin=False, agent=None, temporary=False, viewer=False, roles=None, projects=None, email=None):
    """`temporary` is for a password an administrator chose for someone else: the person must change it when they first sign in. `roles` limits an approver to named roles of
    their agent, `projects` limits an approver or viewer to named projects (None: no limit)."""
    if not NAME.fullmatch(name or ""):
        raise ValueError("A user name is 2 to 40 letters, digits, dots, dashes or underscores, starting with a letter or digit.")
    if admin + viewer + bool(agent) != 1:
        raise ValueError("A user is exactly one of: an administrator, a viewer, or an approver for one agent.")
    if agent and agent not in AGENTS:
        raise ValueError("The agent must be one of: " + ", ".join(AGENTS) + ".")
    if admin and (roles is not None or projects is not None):
        raise ValueError("An administrator reaches everything; roles and projects cannot be limited.")
    roles, projects = _clean_access(agent, roles, projects)
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email.strip()):
        raise ValueError("That is not an email address.")
    check_password(password)
    users = load()
    if find(name):
        raise ValueError("That user name is already taken.")
    salt = secrets.token_bytes(16)
    users.append(dict(name=name, kind="admin" if admin else "viewer" if viewer else "agent", agent=agent or None, roles=roles, projects=projects, email=(email or "").strip() or None, salt=salt.hex(), hash=_hash(password, salt),
                      disabled=False, created=time.strftime("%Y-%m-%dT%H:%M:%S"), must_change=bool(temporary)))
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


_KEEP = object()


def set_access(name, roles=_KEEP, projects=_KEEP):
    """Change which roles and projects an existing user reaches (None removes a limit)."""
    users = load()
    u = next((x for x in users if x["name"].lower() == name.lower()), None)
    if not u:
        raise ValueError("No such user.")
    if u["kind"] == "admin":
        raise ValueError("An administrator reaches everything; there is nothing to limit.")
    r, p = _clean_access(u.get("agent"), u.get("roles") if roles is _KEEP else roles, u.get("projects") if projects is _KEEP else projects)
    u["roles"], u["projects"] = r, p
    save(users)
    return public(u)


def can_approve(u, run_agent, role=""):
    """May this user answer a prompt of this agent for this role? Administrators any; an agent user only their own agent and, if they have a role list, only those roles. A viewer never.
    A question that has no role (a decision outside the approval prompts) is open only to an approver without a role limit."""
    if not u or u["kind"] == "viewer":
        return False
    if u["kind"] == "admin":
        return True
    if u.get("agent") != run_agent:
        return False
    return not u.get("roles") or (bool(role) and short(role) in u["roles"])


def _sees(u, pid):
    return bool(u) and (u["kind"] == "admin" or u.get("projects") is None or pid in u["projects"])


def can_see(u, pid):
    """May this user open this project? Administrators all; others all unless they were given a project list; and anything a person who delegated to them can open."""
    return _sees(u, pid) or any(_sees(d, pid) for d in delegators(u))


# ---- delegation: an approver hands their approvals to another user for a limited time ------------------------------------------------------------------
# An approver (or an administrator, for a backup arrangement) lets another enabled approver or administrator answer what the first could answer: the same agent, roles and projects,
# for at most MAX_DELEGATION_DAYS and never longer than a date written down. It never passes on more than the delegator has, it is not passed on again (depth 1), the delegate signs
# in as themselves, and the answer is recorded as "<delegate> for <delegator>" (separation of duties counts both names as one person). It can be revoked at any time.
MAX_DELEGATION_DAYS = 30


def today():
    return time.strftime("%Y-%m-%d")


def delegations():
    return _read().get("delegations", [])


def is_active(d, on=None):
    return not d.get("revoked") and (on or today()) <= d["until"]


def delegate(frm, to, until, reason, by):
    """Create a delegation. Raises ValueError with a reason a person can act on."""
    src, dst = find(frm), find(to)
    if not src or src["kind"] != "agent" or src.get("disabled"):
        raise ValueError("Only an enabled approver can delegate; an administrator can already approve everything.")
    if not dst or dst.get("disabled") or dst["kind"] not in ("agent", "admin"):
        raise ValueError("The person to delegate to must be an enabled approver or administrator.")
    if dst["kind"] == "admin":
        raise ValueError("An administrator can already approve everything; delegate to another approver.")
    if src["name"] == dst["name"]:
        raise ValueError("Delegate to someone else.")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", until or ""):
        raise ValueError("Give the end date as YYYY-MM-DD.")
    last = time.strftime("%Y-%m-%d", time.localtime(time.time() + MAX_DELEGATION_DAYS * 86400))
    if not today() <= until <= last:
        raise ValueError(f"The end date must be from today to {last} ({MAX_DELEGATION_DAYS} days at most).")
    if not (reason or "").strip():
        raise ValueError("Say why (for example: on leave).")
    data = _read()
    ds = data.get("delegations", [])
    if any(is_active(x) and x["frm"] == src["name"] and x["to"] == dst["name"] for x in ds):
        raise ValueError("That delegation is already active. Revoke it first to change it.")
    row = dict(id=secrets.token_hex(4), frm=src["name"], to=dst["name"], until=until, reason=" ".join(reason.split())[:200], by=by, created=time.strftime("%Y-%m-%dT%H:%M:%S"), revoked=False)
    data["delegations"] = ds + [row]
    data.setdefault("users", load())
    _write(data)
    return row


def revoke(did, by):
    data = _read()
    d = next((x for x in data.get("delegations", []) if x["id"] == did), None)
    if not d:
        raise KeyError("no such delegation")
    d.update(revoked=True, revoked_by=by, revoked_at=time.strftime("%Y-%m-%dT%H:%M:%S"))
    _write(data)
    return d


def delegators(u):
    """The enabled approvers whose active delegations name this user."""
    if not u or u["kind"] == "viewer":
        return []
    names = {d["frm"] for d in delegations() if d["to"].lower() == u["name"].lower() and is_active(d)}
    return [x for x in load() if x["name"] in names and x["kind"] == "agent" and not x.get("disabled")]


def delegates_of(u):
    """The enabled users who hold an active delegation from this approver."""
    names = {d["to"] for d in delegations() if d["frm"] == u["name"] and is_active(d)}
    return [x for x in load() if x["name"] in names and not x.get("disabled")]


def basis(u, run_agent, role="", pid=None):
    """On what right may this user answer this prompt? "" their own; the delegator's name when it is by delegation; None when not at all."""
    if can_approve(u, run_agent, role) and (pid is None or _sees(u, pid)):
        return ""
    for d in delegators(u):
        if can_approve(d, run_agent, role) and (pid is None or _sees(d, pid)):
            return d["name"]
    return None


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if not a or a[0] not in ("add", "list", "disable", "enable", "passwd", "access"):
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
        if cmd == "access":
            kw = {}
            for flag, key in (("--roles", "roles"), ("--projects", "projects")):
                if flag in a:
                    v = a[a.index(flag) + 1]
                    kw[key] = None if v == "all" else [x.strip() for x in v.split(",") if x.strip()]
            print(set_access(name, **kw))
            return
        pw = getpass.getpass("Password: ")
        if pw != getpass.getpass("Again: "):
            sys.exit("The two passwords differ.")
        if cmd == "passwd":
            print(set_password(name, pw))
        else:
            agent = a[a.index("--agent") + 1] if "--agent" in a else None
            lst = lambda f: [x.strip() for x in a[a.index(f) + 1].split(",") if x.strip()] if f in a else None
            print(add(name, pw, "--admin" in a, agent, viewer="--viewer" in a, roles=lst("--roles"), projects=lst("--projects"), email=a[a.index("--email") + 1] if "--email" in a else None))
    except ValueError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
