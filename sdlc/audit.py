"""One append-only audit log for everything that matters: who (actor), what (action), on what (target), the outcome (result), and when.
Each row carries the hash of the row before it, so editing or deleting a row in the middle is detected by `python audit.py verify`.
That makes tampering evident, not impossible: anyone who can write this folder can also rewrite the whole file.

Kinds: model_call, approval, skip, answer, run, tool_call, decision.  Location: $SDLC_AUDIT_LOG, else $SDLC_WORKSPACE/audit.jsonl, else ./audit.jsonl here."""
import fcntl
import hashlib
import json
import os
import pathlib
import sys
import time

try:
    from sdlc import mask
except ImportError:  # run as a script from this folder
    import mask

ROOT = pathlib.Path(__file__).resolve().parent.parent  # the repository root (this file is in sdlc/)


def path():
    if os.environ.get("SDLC_AUDIT_LOG"):
        return pathlib.Path(os.environ["SDLC_AUDIT_LOG"])
    ws = os.environ.get("SDLC_WORKSPACE")
    return (pathlib.Path(ws) if ws else ROOT) / "audit.jsonl"


def near(somewhere):
    """The audit file of the web project that contains this path (a folder with project.json), so in-process approvals land with the project's own log.
    None when $SDLC_AUDIT_LOG is set or the path is not inside a project; the default location then applies."""
    if os.environ.get("SDLC_AUDIT_LOG"):
        return None
    for d in pathlib.Path(somewhere).resolve().parents:
        if (d / "project.json").exists():
            return d / "audit.jsonl"
    return None


def _hash(row):
    return hashlib.sha256(json.dumps({k: v for k, v in row.items() if k != "hash"}, sort_keys=True).encode()).hexdigest()


def log(kind, actor, action, target="", result="", where=None, strict=False, **detail):
    """Append one row. Returns True if it was written. With strict=True a failure raises OSError, so a caller can refuse to act without a record."""
    f = pathlib.Path(where) if where else path()
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        with open(f, "a+") as h:
            fcntl.flock(h, fcntl.LOCK_EX)  # parallel steps write at once
            h.seek(0)
            lines = [x for x in h.read().splitlines() if x.strip()]
            last = json.loads(lines[-1]) if lines else {}
            row = dict(seq=last.get("seq", -1) + 1, t=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), kind=kind, actor=str(actor)[:200],
                       action=mask.mask(str(action))[:300], target=mask.mask(str(target))[:300], result=mask.mask(str(result))[:300], detail=mask.deep(detail), prev=last.get("hash", ""))
            row["hash"] = _hash(row)
            h.write(json.dumps(row) + "\n")
        return True
    except (OSError, ValueError):
        if strict:
            raise OSError("the audit log could not be written")
        return False


def verify(where=None):
    """(True, rows) if the chain is intact, else (False, the seq of the first bad row)."""
    f = pathlib.Path(where) if where else path()
    prev, n = "", 0
    for line in (f.read_text().splitlines() if f.exists() else []):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            return False, n
        if row.get("seq") != n or row.get("prev") != prev or row.get("hash") != _hash(row):
            return False, n
        prev, n = row["hash"], n + 1
    return True, n


if __name__ == "__main__":
    ok, n = verify(sys.argv[2] if len(sys.argv) > 2 else None)
    print(f"audit log intact: {n} rows" if ok else f"audit log BROKEN at row {n}")
    sys.exit(0 if ok else 1)
