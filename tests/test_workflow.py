"""Workflow profiles (v1 every step, v2 grouped stages) and the stage runner that asks for one approval across several documents."""
import pytest

from agents.architect import baseline
from agents.coder import agent as C
from agents.triage import agent as T
from sdlc import core, workflow


def test_v1_is_every_step_and_v2_groups_adjacent_steps_into_one_stage():
    v1, v2 = workflow.stages(T, "v1"), workflow.stages(T, "v2")
    assert list(v1) == list(T.STEPS) and all(s["members"] == [n] and s["entry"] == T.STEPS[n] for n, s in v1.items())
    assert list(v2) == ["intake", "prioritize", "scope"] and v2["intake"]["members"] == ["import", "readiness"]
    prompt, file, roles, prior = v2["intake"]["entry"]
    assert (prompt, file, roles, prior) == ("-", "issue-readiness.md", [T.PRODUCT], [])  # the file later steps build on; nothing outside the stage is needed first
    assert workflow.profile_of({}) == "v1" and workflow.profile_of({"workflow": "v2"}) == "v2" and workflow.profile_of(None) == "v1"
    assert workflow.stages(T, "v2")["prioritize"]["entry"] == T.STEPS["prioritize"]  # a step that is not merged is untouched


def test_merged_steps_must_be_adjacent():
    class Fake:
        STEPS = {"a": ("-", "a.md", ["x"], []), "b": ("-", "b.md", ["x"], []), "c": ("-", "c.md", ["x"], [])}
        MERGES = {"ac": ("a", "c")}
    with pytest.raises(AssertionError, match="not adjacent"):
        workflow.stages(Fake, "v2")


@pytest.fixture
def stage(tmp_path, monkeypatch):
    monkeypatch.setattr(T, "HERE", tmp_path / "ws" / "triage")
    f = tmp_path / "issues.csv"
    f.write_text("id,title,description,acceptance criteria,scope,dependencies,requester,priority\n"
                 'S-1,Guest checkout,"Let a shopper pay without an account so fewer carts are abandoned at the sign-in wall.","Guest can pay with a card",in: checkout,none,Growth,High\n')
    asked = []
    s = dict(f=f, briefs=tmp_path / "ws/triage/briefs", asked=asked, yes=True)
    monkeypatch.setattr(C, "approve", lambda who: asked.append(who) or s["yes"])
    return s


def run(s):
    return core.run_stage("intake", [lambda: T.run_import([str(s["f"])]), T.run_readiness], ask=C.approve)


def test_a_stage_asks_once_and_every_document_gets_its_own_approval_record(stage):
    assert run(stage) is True
    assert stage["asked"] == [T.PRODUCT]  # one question for two documents
    assert baseline.problems(stage["briefs"], {n: T.STEPS[n] for n in ("import", "readiness")}) == []
    logged = [__import__("json").loads(x) for x in (stage["briefs"] / "approvals.log").read_text().splitlines()]
    assert [(r["step"], r["file"]) for r in logged] == [("import", "issue-register.md"), ("readiness", "issue-readiness.md")]  # the same evidence as two separate steps


def test_a_stage_that_is_sent_back_approves_nothing(stage):
    stage["yes"] = False
    assert run(stage) is False
    assert not (stage["briefs"] / "approvals.log").exists()


def test_one_document_with_unmet_checks_blocks_the_whole_stage(stage, monkeypatch):
    monkeypatch.setenv("SDLC_BLOCK_UNMET", "1")  # the test suite turns the block off by default
    monkeypatch.setattr(core, "completion", lambda name, out: ["a section is missing"] if name == "readiness" else [])
    assert run(stage) is False
    assert not (stage["briefs"] / "approvals.log").exists() and stage["asked"][-1].startswith("BLOCKED")


def test_a_step_run_on_its_own_still_asks_and_approves_at_once(stage):
    T.run_import([str(stage["f"])])  # v1 behaviour: no stage is running, so the step signs off by itself
    assert stage["asked"] == [T.PRODUCT] and core.STAGE["parts"] is None
    assert baseline.problems(stage["briefs"], {"import": T.STEPS["import"]}) == []
