"""docs/ACTIONS.md lists every step of Work Intake, Architect, Coder, QA, Review and Release, so the action lists cannot drift from the STEPS tables."""
import pathlib

from agents.architect import agent as A
from agents.coder import agent as C
from agents.qa import agent as Q
from agents.release import agent as L
from agents.review import agent as R
from agents.triage import agent as T

DOC = (pathlib.Path(__file__).resolve().parents[1] / "docs" / "ACTIONS.md").read_text()


def section(title):
    start = DOC.index(title)
    nxt = [DOC.find(h, start + 5) for h in ("\n## ", "\n### ")]
    return DOC[start:min(x for x in nxt if x != -1)] if any(x != -1 for x in nxt) else DOC[start:]


def test_every_step_of_every_agent_is_in_its_section():
    for title, mod in (("## 1. Work Intake", T), ("## 2. Architect", A), ("## 3. Coder", C), ("### QA\n", Q), ("### Review\n", R), ("## 5. Release", L)):
        text = section(title)
        for step in mod.STEPS:
            assert f"`{step}`" in text, f"{title}: step {step} is not in docs/ACTIONS.md"


def test_every_output_file_is_named_next_to_its_step():
    for title, mod in (("## 1. Work Intake", T), ("## 2. Architect", A), ("## 3. Coder", C), ("### QA\n", Q), ("### Review\n", R), ("## 5. Release", L)):
        text = section(title)
        for step, spec in mod.STEPS.items():
            if step in ("correctness", "interfaces", "security", "reliability", "accessibility", "cost"):
                continue  # the six Review checks are shown as one row of `*-findings.md`
            assert f"`{spec[1]}`" in text, f"{title}: output {spec[1]} of {step} is not in docs/ACTIONS.md"
