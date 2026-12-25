"""Local routing must keep the Claude command and its policy flags intact."""
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

from evals import run as evaluation
from sdlc import core, evalgate, providers


class ProviderTests(unittest.TestCase):
    def test_ollama_routes_only_the_child_and_zeroes_estimated_cost(self):
        with tempfile.TemporaryDirectory() as workspace:
            result = json.dumps(dict(result="## Status\nDraft", total_cost_usd=0.25,
                                     usage=dict(input_tokens=7, output_tokens=4), modelUsage={"llama3.2:3b": {}}))
            seen = {}

            def run(cmd, **kwargs):
                seen.update(cmd=cmd, env=kwargs["env"])
                return mock.Mock(stdout=result)

            with mock.patch.dict(os.environ, {"SDLC_MODEL_PROVIDER": "ollama", "SDLC_MODEL": "llama3.2:3b",
                                           "SDLC_WORKSPACE": workspace}), mock.patch.object(core.subprocess, "run", side_effect=run):
                core.AGENTS["provider-test"] = dict(role="test role", tools=core.RO)
                core.sessions.pop("provider-test", None)
                try:
                    self.assertEqual(core.ask("provider-test", "prompt"), "## Status\nDraft")
                finally:
                    core.AGENTS.pop("provider-test", None)
                    core.sessions.pop("provider-test", None)
            self.assertEqual(seen["cmd"][:2], ["claude", "-p"])
            self.assertIn("--disallowedTools", seen["cmd"])
            self.assertEqual(seen["cmd"][seen["cmd"].index("--model") + 1], "llama3.2:3b")
            self.assertEqual(seen["env"]["ANTHROPIC_BASE_URL"], "http://127.0.0.1:11434")
            self.assertEqual(json.loads((pathlib.Path(workspace) / "usage.jsonl").read_text().splitlines()[0])["usd"], 0)

    def test_default_provider_keeps_external_configuration(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_BASE_URL": "https://example.test"}, clear=True):
            self.assertEqual(providers.name(), "claude")
            self.assertEqual(providers.cli_env()["ANTHROPIC_BASE_URL"], "https://example.test")

    def test_local_provider_requires_explicit_model(self):
        with mock.patch.dict(os.environ, {"SDLC_MODEL_PROVIDER": "ollama"}, clear=True):
            with self.assertRaises(ValueError):
                providers.model("")

    def test_provider_change_invalidates_baseline(self):
        old = dict(provider="claude", prompts={}, policies={}, cases="same", models=[])
        new = dict(old, provider="ollama")
        self.assertEqual(evalgate.differences(old, new), ["provider changed (claude -> ollama)"])

    def test_unreached_case_makes_gate_partial_even_with_zero_local_cost(self):
        good = dict(case="one", agent="triage", step="prioritize", prompt_version="v1", model="llama3.2:3b",
                    provider="ollama", calls=1, usd=0, final_met=True, repair_needed=False, found=None,
                    expected=None, violations=None, traj=0, secs=1)
        blocked = dict(good, case="two", calls=0, final_met=False, outcome="prerequisite missing")
        with tempfile.TemporaryDirectory() as workspace:
            folder = pathlib.Path(workspace)
            messages = []
            with mock.patch.object(evaluation, "run_case", side_effect=[good, blocked]):
                code = evaluation.gate([dict(id="one"), dict(id="two")], repeat=1, model="llama3.2:3b",
                                       baseline=folder / "absent.json", results=folder / "results.jsonl",
                                       reports=folder / "reports", out=messages.append)
            self.assertEqual(code, 2)
            self.assertIn("INCOMPLETE: 1/2 cases", "\n".join(messages))
            report = next((folder / "reports").glob("*.json"))
            self.assertEqual(json.loads(report.read_text())["verdict"], "partial")


if __name__ == "__main__":
    unittest.main()
