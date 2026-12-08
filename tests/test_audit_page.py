"""The audit page: filtered rows from the page's log and every project's log, chain status, CSV export, administrators only (web/app.py audit_view)."""
from sdlc import audit

from test_users import U, PW, cookie, team  # noqa: F401
from test_users import web  # noqa: F401
from web import app


def _two(web):
    root = cookie("root")
    a = web("POST", "/api/projects", dict(name="Audit alpha", description="First audited project."), headers=root)[1]["id"]
    b = web("POST", "/api/projects", dict(name="Audit beta", description="Second audited project."), headers=root)[1]["id"]
    audit.log("user", "root", "create", "someone", "")  # the page-level log
    audit.log("approval", "alice", "approve", "design", "ok", where=app.PROJECTS / a / "audit.jsonl")
    audit.log("run", "operator", "start", "coder:plan", "manual", where=app.PROJECTS / b / "audit.jsonl")
    audit.log("approval", "=cmd()", "approve", "plan", "ok", where=app.PROJECTS / b / "audit.jsonl")
    return root, a, b


def test_rows_from_every_log_are_filtered_by_project_kind_actor_and_text(web, team):
    root, a, b = _two(web)
    get = lambda qs="": web("GET", "/api/audit" + qs, headers=root)[1]
    allr = get()
    assert {r["project"] for r in allr["rows"]} >= {"page", a, b} and "approval" in allr["kinds"]
    assert [r["actor"] for r in get(f"?project={a}")["rows"]] == ["alice"]
    assert {r["kind"] for r in get(f"?project={b}&kind=run")["rows"]} == {"run"}
    assert [r["target"] for r in get("?actor=ALI")["rows"]] == ["design"]
    assert [r["target"] for r in get("?q=coder:plan")["rows"]] == ["coder:plan"]
    assert get("?since=2999-01-01")["rows"] == [] and get("?until=2000-01-01")["rows"] == []


def test_the_page_reports_a_broken_chain(web, team):
    root, a, b = _two(web)
    f = app.PROJECTS / a / "audit.jsonl"
    f.write_text(f.read_text().replace("alice", "mallory"))
    c = web("GET", "/api/audit", headers=root)[1]["chains"]
    assert c[a]["ok"] is False and c[b]["ok"] is True


def test_csv_export_neutralises_spreadsheet_formulas_and_follows_the_filter(web, team):
    root, a, b = _two(web)
    import http.client
    st, body = web("GET", f"/api/audit.csv?project={b}", headers=root)
    assert st == 200 and body is not None
    text = body if isinstance(body, str) else str(body)
    assert "time,project,seq,kind,actor" in text and "'=cmd()" in text and "alice" not in text


def test_only_administrators_read_the_audit_page(web, team):
    assert web("GET", "/api/audit", headers=cookie("arch"))[0] == 403 and web("GET", "/api/audit.csv", headers=cookie("arch"))[0] == 403
    assert web("GET", "/api/audit", headers=cookie("root"))[0] == 200
