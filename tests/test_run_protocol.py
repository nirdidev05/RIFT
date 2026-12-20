"""Orchestrator tests with fake runners: order, manifest, resume, official-run guard, test-split guard."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import protocol_common as common
from scripts import run_protocol as protocol

IDS = [f"val-{i:04d}" for i in range(1, 6)]


class FakeMains:
    def __init__(self, fail=None):
        self.calls: list[tuple[str, list[str]]] = []
        self.fail = fail

    def mains(self):
        def make(condition):
            def main(argv):
                self.calls.append((condition, list(argv)))
                if condition == self.fail:
                    return 1
                directory = Path(argv[argv.index("--output-dir") + 1])  # a completed run leaves its rows behind
                directory.mkdir(parents=True, exist_ok=True)
                ids = argv[argv.index("--ids") + 1:] if "--ids" in argv else IDS
                (directory / "results.jsonl").write_text("".join(json.dumps({"id": i}) + "\n" for i in ids))
                return 0
            return main
        return {c: make(c) for c in "ABC"}


class OrchestrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def go(self, fake, **overrides):
        values = dict(protocol_id="p1", source_root=Path("/src"), runs_root=self.root, query_ids=None,
                      expected_ids=IDS, seed=7, mains=fake.mains(), log=lambda *_: None)
        values.update(overrides)
        return protocol.orchestrate(**values)

    def test_a_run_is_a_technical_preflight_unless_it_is_explicitly_official(self):
        fake = FakeMains()
        record = self.go(fake, query_ids=IDS[:3])
        self.assertEqual(record["plan"]["purpose"], "technical_preflight")
        for condition in "ABC":
            ident = json.loads((protocol.run_directory(self.root, condition, "p1") / "protocol_manifest.json").read_text())["identification"]
            self.assertEqual((ident["purpose"], ident["official_eligible"]), ("technical_preflight", False))

    def test_an_official_orchestration_refuses_a_subset_a_simulation_or_an_unknown_purpose(self):
        for overrides in ({"query_ids": IDS[:3]}, {"simulated": True}, {"purpose": "whatever"}):
            fake = FakeMains()
            with self.assertRaises(protocol.ProtocolError):
                self.go(fake, **{"purpose": common.PURPOSE_OFFICIAL, **overrides})
            self.assertEqual(fake.calls, [])

    def test_order_is_a_deterministic_permutation_that_depends_on_seed_and_id(self):
        first = protocol.condition_order("p1", 7)
        self.assertEqual(first, protocol.condition_order("p1", 7))
        self.assertEqual(sorted(first), ["A", "B", "C"])
        orders = {tuple(protocol.condition_order(f"p{i}", s)) for i in range(20) for s in range(5)}
        self.assertGreater(len(orders), 1)

    def test_calls_follow_the_recorded_order_sequentially_with_identical_queries(self):
        fake = FakeMains()
        record = self.go(fake)
        self.assertEqual([c for c, _ in fake.calls], record["plan"]["order"])
        self.assertEqual([c["condition"] for c in record["calls"]], record["plan"]["order"])
        self.assertEqual(record["concurrency"], 1)
        for condition, argv in fake.calls:
            self.assertEqual(argv[argv.index("--split") + 1], "validation")
            self.assertEqual(argv[argv.index("--experiment-id") + 1], f"p1-{condition.lower()}")
            self.assertNotIn("--ids", argv)  # full validation set
            self.assertNotIn("test", argv)
        self.assertTrue(all(c["returncode"] == 0 and c["started_utc"] and c["finished_utc"] for c in record["calls"]))
        stored = json.loads((self.root / "protocol" / "p1" / protocol.ORCHESTRATION_MANIFEST).read_text())
        self.assertEqual(stored["plan"]["ids_sha256"], protocol.ids_hash(IDS))

    def test_subset_ids_are_forwarded_to_every_condition_and_unknown_ids_refused(self):
        fake = FakeMains()
        self.go(fake, query_ids=IDS[:3])
        for _, argv in fake.calls:
            self.assertEqual(argv[argv.index("--ids") + 1:][:3], IDS[:3])
        with self.assertRaises(protocol.ProtocolError):
            self.go(FakeMains(), protocol_id="p2", query_ids=["val-9999"])

    def test_failure_stops_the_protocol_and_is_recorded(self):
        order = protocol.condition_order("p1", 7)
        fake = FakeMains(fail=order[1])
        with self.assertRaises(protocol.ProtocolError):
            self.go(fake)
        self.assertEqual([c for c, _ in fake.calls], order[:2])  # the third never started
        stored = json.loads((self.root / "protocol" / "p1" / protocol.ORCHESTRATION_MANIFEST).read_text())
        self.assertEqual([c["returncode"] for c in stored["calls"]], [0, 1])

    def test_resume_skips_completed_conditions_and_refuses_a_different_plan(self):
        order = protocol.condition_order("p1", 7)
        with self.assertRaises(protocol.ProtocolError):
            self.go(FakeMains(fail=order[1]))
        again = FakeMains()
        self.go(again, resume=True)
        self.assertEqual([c for c, _ in again.calls], order[1:])  # the first one is not rerun
        for changed in (dict(seed=8), dict(query_ids=IDS[:2]), dict(simulated=True)):
            with self.subTest(changed), self.assertRaisesRegex(protocol.ProtocolError, "differs"):
                self.go(FakeMains(), resume=True, **changed)

    def test_existing_orchestration_without_resume_and_resume_without_orchestration_are_refused(self):
        self.go(FakeMains())
        with self.assertRaises(protocol.ProtocolError):
            self.go(FakeMains())
        with self.assertRaises(protocol.ProtocolError):
            self.go(FakeMains(), protocol_id="never-started", resume=True)


class CommandTests(unittest.TestCase):
    def test_official_run_is_refused_without_explicit_confirmation_and_calls_nothing(self):
        error = io.StringIO()
        with (
            patch.object(protocol, "orchestrate") as orchestrate,
            patch.object(protocol, "_runner_mains") as mains,
            contextlib.redirect_stderr(error),
        ):
            code = protocol.main(["run", "--protocol-id", "x", "--source-root", "/nonexistent"])
        self.assertEqual(code, 2)
        self.assertIn("--confirm-official-run", error.getvalue())
        orchestrate.assert_not_called()
        mains.assert_not_called()

    def test_confirmation_is_never_a_default(self):
        parser = protocol.build_parser()
        self.assertFalse(parser.parse_args(["run", "--protocol-id", "x"]).confirm_official_run)

    def test_preflight_is_limited_to_three_to_five_queries(self):
        parser = protocol.build_parser()
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            parser.parse_args(["preflight", "--count", "150"])

    def test_the_test_split_cannot_be_opened_inside_the_guard(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "eval_test.jsonl"
            staging = Path(directory) / "staging.txt"
            staging.write_text("{}\n")
            staging.rename(target)  # created without opening a test-split name (the suite may run under the guard)
            with common.forbid_test_split():
                with self.assertRaises(common.TestSplitAccessError):
                    open(target)
                with self.assertRaises(common.TestSplitAccessError):
                    target.read_text()
                (Path(directory) / "eval_validation.jsonl").write_text("{}\n")  # other files stay usable
            if not common._guard_depth:  # outside any guard the hook is inert
                self.assertEqual(target.read_text(), "{}\n")

    def test_classification_statuses(self):
        cases = [
            ({"adapter_status": "ok", "schema_valid": True, "error": None}, "success"),
            ({"adapter_status": "invalid_json", "error": "adapter_invalid_json"}, "parse_error"),
            ({"adapter_status": "schema_invalid", "error": "adapter_schema_invalid"}, "parse_error"),
            ({"adapter_status": "provider_error", "error": "adapter_provider_error"}, "generation_error"),
            ({"adapter_status": None, "error": "condition_c_packing_error"}, "generation_error"),
            ({"error": "input_error: blank"}, "input_error"),
            ({"adapter_status": "weird", "error": "x"}, "generation_error"),
        ]
        for row, expected in cases:
            self.assertEqual(common.classify_row_status(row)[0], expected, row)
        self.assertEqual(common.classify_row_status({"adapter_status": None, "error": "condition_c_packing_error"})[1],
                         "pipeline_stage:packing")


if __name__ == "__main__":
    unittest.main()
