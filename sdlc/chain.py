"""What an approval was made against. When the scope, the design or the code changes after an approval, the approval is out of date and must be repeated.

code_fingerprint: one hash of the production files in a repository's working tree (tests are left out, because QA adds tests and that must not
invalidate its own earlier approvals). It does not look at commits, so the same files give the same hash however they were committed."""
import hashlib
import pathlib
import subprocess
import time

from agents.coder import agent as C

_CACHE = {}  # repo -> (time, hash): the page asks on every poll, hashing a repository each time would be wasteful
TTL = 5.0
MAX_FILE = 2_000_000  # a larger file is hashed by its size and name only; ponytail: a swap of equal length inside a huge file is not seen


def sha(data):
    return hashlib.sha256(data).hexdigest()


def code_fingerprint(repo):
    if not repo or not pathlib.Path(repo).is_dir():
        return ""
    hit = _CACHE.get(str(repo))
    if hit and time.time() - hit[0] < TTL:
        return hit[1]
    r = subprocess.run(["git", "-C", str(repo), "ls-files", "-z", "--cached", "--others", "--exclude-standard"], capture_output=True, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        return ""
    h = hashlib.sha256()
    for name in sorted(set(x for x in r.stdout.decode(errors="replace").split("\0") if x)):
        if C.is_test_path(name):
            continue
        p = pathlib.Path(repo) / name
        if p.is_file():
            h.update(name.encode() + b"\0")
            h.update(p.read_bytes() if p.stat().st_size <= MAX_FILE else str(p.stat().st_size).encode())
    _CACHE[str(repo)] = (time.time(), h.hexdigest())
    return h.hexdigest()


def file_sha(path):
    p = pathlib.Path(path)
    return sha(p.read_bytes()) if p.is_file() else ""
