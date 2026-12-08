"""Structured results from subagents, and the parent's reconciliation of them (on top of core.delegate).

A subagent must answer with JSON: {"findings": [{"severity": high|medium|low|info, "claim": "...", "evidence": {"file": "...", "line": 12, "quote": "text copied from the file"}}],
"confidence": high|medium|low, "not_checked": ["..."]}. A finding is kept only if its evidence checks out: the file exists under one of the allowed folders and the quote really
appears in it. Findings that fail are dropped and counted, never passed on. A reply that is not valid JSON gets one repair in a fresh conversation. The parent then merges the
results in code (duplicates joined, disagreements listed) and puts the table in its own document; a subagent never writes the official document.
"""
import json
import pathlib
import re

from sdlc import core

SEVERITY = ("high", "medium", "low", "info")
CONFIDENCE = ("high", "medium", "low")
FORMAT = ('Answer with one JSON object and nothing else: {"findings": [{"severity": "high|medium|low|info", "claim": "one sentence", "evidence": {"file": "path as you read it", '
          '"line": 12, "quote": "a short passage copied exactly from that file"}}], "confidence": "high|medium|low", "not_checked": ["what you did not look at"]}. '
          "Every finding needs evidence from a file you read. No evidence, no finding. An empty findings list is a valid answer.")
norm = lambda t: " ".join(str(t).split()).lower()


def parse(text):
    """The JSON object in a reply (a fenced block is fine); ValueError with a reason a person can read when it is not usable."""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("the reply has no JSON object")
    try:
        d = json.loads(m.group(0))
    except ValueError as e:
        raise ValueError(f"the JSON does not parse ({e})")
    if not isinstance(d, dict) or not isinstance(d.get("findings"), list):
        raise ValueError('the JSON has no "findings" list')
    if d.get("confidence") not in CONFIDENCE:
        raise ValueError('"confidence" must be high, medium or low')
    if not isinstance(d.get("not_checked", []), list):
        raise ValueError('"not_checked" must be a list')
    return d


def verified(f, roots):
    """Why a finding is not acceptable, or "" when its evidence checks out."""
    if not isinstance(f, dict) or f.get("severity") not in SEVERITY or not str(f.get("claim", "")).strip():
        return "no valid severity or claim"
    ev = f.get("evidence")
    if not isinstance(ev, dict) or not str(ev.get("file", "")).strip() or not str(ev.get("quote", "")).strip():
        return "no evidence (file and quote)"
    for root in roots:
        p = (pathlib.Path(root) / str(ev["file"])).resolve() if not pathlib.Path(str(ev["file"])).is_absolute() else pathlib.Path(str(ev["file"])).resolve()
        if p.is_file() and pathlib.Path(root).resolve() in (p, *p.parents):
            try:
                text = p.read_text(errors="replace")
            except OSError:
                continue
            return "" if norm(ev["quote"]) in norm(text) else "the quote is not in the file"
    return "the file was not found in the allowed folders"


def delegate_findings(name, prompt, role, roots):
    """Run one subagent and return {name, findings (verified), dropped (why), confidence, not_checked} or {name, error}. `roots` are the folders its evidence may come from."""
    ask = f"{prompt}\n\n{FORMAT}"
    for attempt in (1, 2):
        out = core.delegate(name if attempt == 1 else f"{name}-fix", ask, role)
        if out.startswith("Error:"):
            return dict(name=name, error=out)
        try:
            d = parse(out)
            break
        except ValueError as e:
            if attempt == 2:
                return dict(name=name, error=f"Error: the subagent's reply was not usable twice ({e}).")
            ask = f"{prompt}\n\nYour earlier reply could not be used: {e}.\n\n{FORMAT}"
    kept, dropped = [], []
    for f in d["findings"]:
        why = verified(f, roots)
        (dropped.append(why) if why else kept.append(dict(severity=f["severity"], claim=" ".join(str(f["claim"]).split())[:500], file=str(f["evidence"]["file"]),
                                                          line=f["evidence"].get("line"), quote=" ".join(str(f["evidence"]["quote"]).split())[:300])))
    core.trace("subagent_result", name=name, findings=len(kept), dropped=len(dropped), reasons=sorted(set(dropped))[:5], confidence=d["confidence"])
    return dict(name=name, findings=kept, dropped=dropped, confidence=d["confidence"], not_checked=[str(x)[:200] for x in d.get("not_checked", [])])


def reconcile(results):
    """Merge the subagents' results: the same claim, severity and place from several subagents becomes one finding with all their names; different severities for the same
    place are listed as conflicts for the parent (and then a person) to decide. Failed subagents are listed, never silently ignored."""
    merged, conflicts, failed = {}, [], []
    for r in results:
        if "error" in r:
            failed.append(f"{r['name']}: {r['error'][:200]}")
            continue
        for f in r["findings"]:
            same = merged.setdefault((f["file"], f["line"], norm(f["claim"]), f["severity"]), dict(f, by=[]))  # the same claim at another severity stays separate, so the disagreement shows
            same["by"].append(r["name"])
    items = sorted(merged.values(), key=lambda f: (SEVERITY.index(f["severity"]), f["file"], f["line"] or 0))
    place = {}
    for f in items:
        place.setdefault((f["file"], f["line"]), []).append(f)
    for (file, line), fs in place.items():
        if len({f["severity"] for f in fs}) > 1 and len({n for f in fs for n in f["by"]}) > 1:
            conflicts.append(f"{file}{':' + str(line) if line else ''}: " + "; ".join(f"{', '.join(f['by'])} say {f['severity']}" for f in fs))
    return dict(findings=items, conflicts=conflicts, failed=failed, dropped=sum(len(r.get("dropped", [])) for r in results),
                not_checked=sorted({x for r in results for x in r.get("not_checked", [])}), confidence={r["name"]: r["confidence"] for r in results if "confidence" in r})


def render(rec):
    """The reconciliation as markdown for the parent's document, with every finding attributed to the subagents that raised it."""
    out = ["| Severity | Finding | Evidence | Raised by |", "|---|---|---|---|"]
    out += [f"| {f['severity']} | {f['claim']} | `{f['file']}{':' + str(f['line']) if f['line'] else ''}` \"{f['quote'][:120]}\" | {', '.join(f['by'])} |" for f in rec["findings"]] or ["| - | No findings with verified evidence | - | - |"]
    if rec["conflicts"]:
        out += ["", "**Subagents disagree (decide before approving):**"] + [f"- {c}" for c in rec["conflicts"]]
    if rec["failed"]:
        out += ["", "**Subagents that did not deliver:**"] + [f"- {c}" for c in rec["failed"]]
    if rec["dropped"]:
        out += ["", f"{rec['dropped']} finding(s) were dropped because their evidence did not check out."]
    if rec["not_checked"]:
        out += ["", "**Not checked:** " + "; ".join(rec["not_checked"])]
    return "\n".join(out)
