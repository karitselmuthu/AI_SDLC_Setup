import subprocess
import sys

import gates


def test_the_gate_table_matches_the_code():
    assert subprocess.run([sys.executable, str(gates.ROOT / "gates.py"), "--check"]).returncode == 0, "run `python gates.py` and commit docs/GATES.md"


def test_every_step_of_every_agent_names_who_approves_it():
    text = gates.build()
    for agent, _, _, *_ in gates.app.PIPELINE:
        if agent in gates.app.MODS:
            for name in gates.app.MODS[agent].STEPS:
                assert f"(`{name}`)" in text
    assert text.count("never automatic |") == len(gates.app.NEVER_AUTO)
