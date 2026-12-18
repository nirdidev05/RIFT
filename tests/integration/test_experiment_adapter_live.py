"""Opt-in live smoke test for the pinned Ollama model and shared adapter."""
import os
import unittest
from datetime import date

from scripts.experiment_adapter import ExperimentAdapter


@unittest.skipUnless(
    os.environ.get("RIFT_RUN_EXPERIMENT_LIVE") == "1",
    "set RIFT_RUN_EXPERIMENT_LIVE=1 with the pinned local Ollama model installed",
)
class ExperimentAdapterLiveTests(unittest.TestCase):
    def test_prompt_only_smoke_uses_pinned_model(self):
        trace = ExperimentAdapter().run(
            "Two travellers from Lyon to Alger, one way, leaving on 2027-01-15, "
            "with a budget of 500 EUR per person.",
            experiment_id="live-smoke",
            condition="A",
            query_id="live-smoke-001",
            reference_date=date(2026, 12, 1),
        )
        self.assertEqual(trace.status, "ok", trace.validation_errors)
        self.assertTrue(trace.schema_valid)
        self.assertEqual(trace.model_name, "qwen2.5-7b-coalition-s0")
        self.assertTrue(trace.raw_model_response)


if __name__ == "__main__":
    unittest.main()
