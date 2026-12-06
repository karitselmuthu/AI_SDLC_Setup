"""Set up the local container deployment scenario (docs/release/SCENARIOS.md, section 5).

    python scenarios/local_container/setup_scenario.py [--workdir DIR]

It copies the sample service into a scratch git repository (DIR, default portfolio/work/scenario-local), builds three local images with Docker, and writes for each release a
release request and a deployment profile ready to hand to the Release agent:

    todo-demo:1.0.0   the version already running (the rollback target)
    todo-demo:1.0.1   a good release over 1.0.0
    todo-demo:1.0.2   a bad release over 1.0.1: it starts, but its /health answers 500

Needs a running Docker engine (for example `colima start`). Nothing is pushed anywhere and no cloud account is touched.
"""
import argparse
import json
import pathlib
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone

HERE = pathlib.Path(__file__).resolve().parent
IMAGE = "todo-demo"
RELEASES = [("1.0.0", False, None), ("1.0.1", False, "1.0.0"), ("1.0.2", True, "1.0.1")]  # version, built unhealthy, the version it replaces
PORT = 8081


def request_text(version, previous, commit, image_id, now):
    """The release request, with every field the Release agent copies from it. The window is in UTC and open around `now`."""
    start, end = now - timedelta(hours=1), now + timedelta(hours=8)
    return (f"# Release request\nArtifact: {IMAGE}:{version}\nVersion: {version}\nSource commit: {commit}\nChecksum: {image_id}\nTarget environment: staging\nPromotion path: staging\n"
            f"Release window: {start:%Y-%m-%d %H:%M} to {end:%Y-%m-%d %H:%M} UTC\nChange freeze: none\nRelease Manager: R. Manager\n"
            "Rollback criteria: the health path fails twice in a row\nDependencies: none\nBuild record: local docker build of the scenario folder\nLinked change: none\n\n"
            f"Deployment: replace the local container {IMAGE} with image {IMAGE}:{version}. The previous image is {IMAGE}:{previous}.\n")


def profile(version, previous):
    return dict(service="docker", image=f"{IMAGE}:{version}", previous_image=f"{IMAGE}:{previous}", container=IMAGE, host_port=PORT, container_port=8000, health_path="/health")


def sh(*cmd, cwd=None, run=subprocess.run):
    return run(list(cmd), cwd=cwd, capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL).stdout.strip()


def setup(workdir, run=subprocess.run, now=None):
    """Build the repository, the images, the requests and the profiles. Returns {version: {request, profile, image_id}}."""
    work = pathlib.Path(workdir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    app = work / "app"
    app.mkdir(exist_ok=True)
    for name in ("server.py", "Dockerfile"):
        shutil.copy2(HERE / name, app / name)
    git = lambda *a: sh("git", "-C", str(work), *a, run=run)
    if not (work / ".git").exists():
        git("init", "-q")
    git("add", ".")
    git("-c", "user.name=scenario", "-c", "user.email=scenario@example.invalid", "commit", "-qm", "sample service", "--allow-empty")
    commit = git("rev-parse", "HEAD")
    now, out = now or datetime.now(timezone.utc), {}
    (work / "requests").mkdir(exist_ok=True)
    (work / "profiles").mkdir(exist_ok=True)
    for version, bad, previous in RELEASES:
        sh("docker", "build", "-q", "-t", f"{IMAGE}:{version}", "--build-arg", f"VERSION={version}", "--build-arg", f"BAD={int(bad)}", str(app), run=run)
        image_id = sh("docker", "image", "inspect", f"{IMAGE}:{version}", "--format", "{{.Id}}", run=run).removeprefix("sha256:")
        entry = dict(image_id=image_id)
        if previous:
            req, prof = work / "requests" / f"release-{version}.md", work / "profiles" / f"docker-{version}.json"
            req.write_text(request_text(version, previous, commit, image_id, now))
            prof.write_text(json.dumps(profile(version, previous), indent=1))
            entry.update(request=str(req), profile=str(prof))
        out[version] = entry
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--workdir", default=str(HERE.parents[1] / "portfolio" / "work" / "scenario-local"))
    a = ap.parse_args(argv)
    try:
        res = setup(a.workdir)
    except (OSError, subprocess.CalledProcessError) as e:
        sys.exit(f"Could not set the scenario up (is the Docker engine running?): {(getattr(e, 'stderr', '') or e)!s:.300}")
    print(f"Scenario ready in {a.workdir} (the repository to give the Release agent).")
    for version, e in res.items():
        print(f"  {IMAGE}:{version}  image id {e['image_id'][:12]}" + (f"\n      request {e['request']}\n      profile {e['profile']}" if "request" in e else "  (already running: the rollback target)"))


if __name__ == "__main__":
    main()
