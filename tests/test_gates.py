import subprocess
import sys

from sdlc import gates


def test_the_gate_table_matches_the_code():
    assert subprocess.run([sys.executable, "-m", "sdlc.gates", "--check"], cwd=str(gates.ROOT)).returncode == 0, "run `python3 -m sdlc.gates` and commit docs/GATES.md"


def test_every_step_of_every_agent_names_who_approves_it():
    text = gates.build()
    for agent, _, _, *_ in gates.app.PIPELINE:
        if agent in gates.app.MODS:
            for name in gates.app.MODS[agent].STEPS:
                assert f"(`{name}`)" in text
    assert text.count("never automatic |") == len(gates.app.NEVER_AUTO)
