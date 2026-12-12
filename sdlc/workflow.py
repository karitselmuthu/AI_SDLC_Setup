"""Workflow profiles. v1 is the full step list of every agent. v2 groups adjacent steps into stages (the agent's MERGES): the page shows one stage, the stage runs
every member step with its own checks and its own approval records, and the people who must approve are asked once. A project chooses with "workflow": "v2" in project.json."""


def profile_of(project):
    return "v2" if (project or {}).get("workflow") == "v2" else "v1"


def stages(mod, profile="v1"):
    """name -> dict(members=[step names], entry=(prompt, file, roles, prior)) in order. A v1 stage is one step. A merged stage's file is its last member's (the one later steps
    build on), its roles are every member's roles, and its prior files are what the members need that no member of the stage produces."""
    merges = dict(getattr(mod, "MERGES", {})) if profile == "v2" else {}
    members = {m[0]: (name, m) for name, m in merges.items()}
    inside = {s for m in merges.values() for s in m[1:]}
    names = list(mod.STEPS)
    for name, m in merges.items():
        at = [names.index(s) for s in m]
        assert at == list(range(at[0], at[0] + len(m))), f"{name}: the steps {m} are not adjacent"
    out = {}
    for step, ent in mod.STEPS.items():
        if step in inside:
            continue
        if step in members:
            name, mem = members[step]
            ents = [mod.STEPS[s] for s in mem]
            files = [e[1] for e in ents]
            roles = list(dict.fromkeys(r for e in ents for r in (e[2] if isinstance(e[2], list) else [e[2]])))
            prior = list(dict.fromkeys(p for e in ents for p in e[3] if p not in files))
            prompt = next((e[0] for e in ents if e[0] != "-"), "-")
            out[name] = dict(members=list(mem), entry=(prompt, files[-1], roles, prior))
        else:
            out[step] = dict(members=[step], entry=ent)
    return out
