"""Tests of the complementary D-versus-B experiment: separate statistical family, freeze, single evaluation.

Only synthetic runs and test doubles: no model, no inference, no real validation or test data.
"""

from __future__ import annotations

import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from scripts import d_vs_b_analysis as analysis
from scripts import protocol_common as common
from scripts import d_experiment_state as state, protocol_stats, run_d_experiment as experiment

FIELDS = ["destination", "budget_per_person", "origin"]
CONTEXT_OK = [{"type": "request", "fits": True, "required_tokens": 1500, "prompt_tokens": 400, "chat_tokens": 450, "messages_sha256": "m"},
              {"type": "response", "messages_sha256": "m", "chat_tokens": 450, "prompt_tokens": 400, "num_ctx": 4096,
               "prompt_eval_count": 380, "eval_count": 120, "done_reason": "stop"}]


def records(n=12):
    return [{"id": f"val-{i:04d}", "text": "t", "reference_date": "2028-03-06", "case_type": "v_x" if i % 2 else "d_y",
             "expected": {"destination": "Rome", "budget_per_person": 500, "origin": "Lyon"}} for i in range(1, n + 1)]


def scorer(record, parsed):
    fields = {f: int(parsed.get(f) == record["expected"].get(f)) for f in FIELDS}
    return {"exact": int(all(fields.values())), "fields": fields,
            "kinds": {f: "correct" if fields[f] else "incorrect" for f in FIELDS}, "expected_status": "ready", "actual_status": "ready"}


def manifest(condition, **over):
    base = {"condition": condition, "split": "validation", "retrieval_only": False, "dataset_sha256": "d" * 64, "model_digest": "m" * 64,
            "parameters": {"model_name": "q", "generation": {"temperature": 0}, "prompt_version": "v3", "system_prompt_sha256": "p",
                           "output_schema_sha256": "s", "pipeline": {"corpus_sha256": "c", "dense": {"top_k": 20}, "packing": {"max_demos": 5},
                                                                     "condition": condition, "base_condition": "B", "guard": {"x": 1}}}}
    base.update(over)
    return base


def row(i, output, **extra):
    return {"id": i, "adapter_status": "ok", "schema_valid": True, "error": None, "parsed_output": output, "accepted_ids": ["t-1", "t-2"],
            "skipped_ids": [], "demo_block_sha256": f"blk-{i}", "demo_token_count": 900, "latency_ms": {"total": 10.0}, **extra}


GOOD = {"destination": "Rome", "budget_per_person": 500, "origin": "Lyon"}
INVENTED = {"destination": "Rome", "budget_per_person": 900, "origin": "Lyon"}
GUARDED = {"destination": "Rome", "budget_per_person": None, "origin": "Lyon"}


def write_run(directory: Path, condition, rows, *, man=None, context=True):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "run_manifest.json").write_text(json.dumps(man or manifest(condition)), encoding="utf-8")
    (directory / "results.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    if context:
        (directory / "context_checks.jsonl").write_text("\n".join(json.dumps(e) for e in CONTEXT_OK * len(rows)) + "\n", encoding="utf-8")


def load(directory):
    from scripts import protocol_consolidate as consolidate

    return consolidate.load_run(directory)


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.records = records()

    def runs(self, b_outputs, d_raw, d_guarded, *, d_man=None, d_rows_extra=None):
        ids = [r["id"] for r in self.records]
        write_run(self.tmp / "b", "B", [row(i, o) for i, o in zip(ids, b_outputs)])
        write_run(self.tmp / "d", "D", [row(i, g, raw_output=r, guard_applied=True, guard=None, **(d_rows_extra or {})) for i, r, g in zip(ids, d_raw, d_guarded)], man=d_man)
        return load(self.tmp / "b"), load(self.tmp / "d")

    def test_guard_effect_is_attributed_to_the_guard_and_tested_in_one_separate_family(self):
        n = len(self.records)
        b = [GOOD] * (n - 3) + [INVENTED] * 3                 # B is wrong on 3 queries
        d_guarded = [GOOD] * (n - 3) + [GUARDED] * 3          # the Guard cannot fix them here (the reference is 500)
        d_guarded[0] = GUARDED                                 # and it BREAKS one correct value (false rejection)
        b[0] = GOOD
        result = analysis.analyze(*self.runs(b, b, d_guarded), self.records, scorer, replications=200)
        p = result["primary"]
        self.assertEqual((p["B_only_correct"], p["D_only_correct"]), (1, 0))
        self.assertAlmostEqual(p["difference_pp_D_minus_B"], -100 / 12, places=3)
        self.assertEqual(p["p_value"], protocol_stats.mcnemar_exact(0, 1))
        self.assertEqual(result["family"], "rift-d-vs-b-v1")
        self.assertIn("separate", analysis.__doc__.lower())
        self.assertNotIn("p_holm", json.dumps(result))          # a family of one test: no Holm adjustment
        self.assertEqual(result["queries_broken_by_guard"], ["val-0001"])
        self.assertEqual(result["queries_fixed_by_guard"], [])
        self.assertEqual(result["reproducibility_of_raw_output"]["identical"], 12)
        self.assertIn("Partial independence", result["independence_statement"])

    def test_a_reference_null_makes_a_rejection_a_fix(self):
        recs = self.records
        for r in recs[:2]:
            r["expected"] = {"destination": "Rome", "budget_per_person": None, "origin": "Lyon"}
        n = len(recs)
        b = [INVENTED] * 2 + [GOOD] * (n - 2)
        d = [GUARDED] * 2 + [GOOD] * (n - 2)
        result = analysis.analyze(*self.runs(b, b, d), recs, scorer, replications=200)
        self.assertEqual(result["primary"]["D_only_correct"], 2)
        self.assertEqual(result["queries_fixed_by_guard"], ["val-0001", "val-0002"])
        self.assertEqual(result["primary"]["p_value"], protocol_stats.mcnemar_exact(2, 0))   # 0.5: two discordant pairs cannot reach 0.05

    def test_a_raw_output_that_differs_from_b_is_reported_and_excluded_from_the_sensitivity_analysis(self):
        n = len(self.records)
        b = [GOOD] * n
        d_raw = [GOOD] * (n - 1) + [INVENTED]                  # D's model answered differently on the last query
        result = analysis.analyze(*self.runs(b, d_raw, d_raw), self.records, scorer, replications=200)
        self.assertEqual(result["reproducibility_of_raw_output"]["different"], ["val-0012"])
        self.assertEqual(result["sensitivity_identical_raw_outputs_only"]["queries"], 11)

    def test_non_comparable_runs_are_refused(self):
        n = len(self.records)
        for change, label in (({"model_digest": "x" * 64}, "model"), ({"dataset_sha256": "y" * 64}, "dataset")):
            d_man = manifest("D", **change)
            with self.assertRaises(analysis.AnalysisError, msg=label):
                analysis.analyze(*self.runs([GOOD] * n, [GOOD] * n, [GOOD] * n, d_man=d_man), self.records, scorer, replications=50)

    def test_different_demonstrations_are_refused(self):
        n = len(self.records)
        with self.assertRaises(analysis.AnalysisError):
            analysis.analyze(*self.runs([GOOD] * n, [GOOD] * n, [GOOD] * n, d_rows_extra={"demo_block_sha256": "other"}), self.records, scorer, replications=50)

    def test_a_different_retrieval_configuration_is_refused(self):
        n = len(self.records)
        d_man = manifest("D")
        d_man["parameters"]["pipeline"]["dense"] = {"top_k": 10}
        with self.assertRaises(analysis.AnalysisError):
            analysis.analyze(*self.runs([GOOD] * n, [GOOD] * n, [GOOD] * n, d_man=d_man), self.records, scorer, replications=50)

    def test_a_context_window_violation_is_refused(self):
        n = len(self.records)
        b, d = self.runs([GOOD] * n, [GOOD] * n, [GOOD] * n)
        bad = [dict(e, done_reason="length") if e["type"] == "response" else e for e in CONTEXT_OK * n]
        (self.tmp / "d" / "context_checks.jsonl").write_text("\n".join(json.dumps(e) for e in bad) + "\n", encoding="utf-8")
        with self.assertRaises(analysis.AnalysisError):
            analysis.analyze(b, load(self.tmp / "d"), self.records, scorer, replications=50)

    def test_the_report_is_written_without_touching_the_abc_family(self):
        n = len(self.records)
        result = analysis.analyze(*self.runs([GOOD] * n, [GOOD] * n, [GOOD] * n), self.records, scorer, replications=100)
        analysis.write_outputs(result, self.tmp / "out")
        text = (self.tmp / "out" / "report.md").read_text(encoding="utf-8")
        self.assertIn("rift-d-vs-b-v1", text)
        self.assertIn("Indépendance", text)
        self.assertNotIn("Holm", text)


class FreezeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "repo"
        for path in experiment.COMPONENTS:
            target = self.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(experiment.ROOT / path, target)
        write_run(self.tmp / "b", "B", [row("val-0001", GOOD)])
        self.freeze = {"family": analysis.FAMILY_ID, "guard": __import__("rift_d.guard", fromlist=["x"]).guard_identity(),
                       "components_sha256": {p: experiment.lf_sha256(self.root / p) for p in experiment.COMPONENTS},
                       "baseline_B": experiment._baseline_identity(self.tmp / "b") if False else
                       {"files_sha256": {n: experiment.lf_sha256(self.tmp / "b" / n) for n in experiment.BASELINE_FILES}}}
        self.freeze["configuration_sha256"] = experiment.configuration_sha256(self.freeze)

    def failed(self):
        return [c["check"] for c in experiment.verify_freeze(self.freeze, self.root, self.tmp / "b") if not c["ok"]]

    def test_an_untouched_freeze_verifies(self):
        self.assertEqual(self.failed(), [])

    def test_a_modified_component_is_detected(self):
        (self.root / "scripts/condition_d_pipeline.py").write_text("# changed\n", encoding="utf-8")
        self.assertIn("component unchanged: scripts/condition_d_pipeline.py", self.failed())

    def test_a_different_guard_identity_is_detected(self):
        self.freeze["guard"] = {"guard_version": "d-guard-8", "guard_sha256": "0" * 64}
        self.assertIn("Guard SHA-256 = frozen Guard", self.failed())

    def test_a_modified_b_baseline_is_detected(self):
        (self.tmp / "b" / "results.jsonl").write_text("{}\n", encoding="utf-8")
        self.assertIn("B baseline unchanged: results.jsonl", self.failed())

    def test_the_freeze_pins_every_required_component(self):
        del self.freeze["components_sha256"]["rift_d/guard.py"]
        self.assertIn("every required component is frozen", self.failed())

    def test_the_committed_freeze_still_verifies_for_every_component_and_the_guard(self):
        """The repository freeze (D_FREEZE.json) is a tripwire: editing the Guard or any frozen D component fails here.
        The B baseline files live in the ignored runs/ directory, so only components and the Guard are checked."""
        freeze = json.loads((experiment.ROOT / "D_FREEZE.json").read_text(encoding="utf-8"))
        freeze = {**freeze, "baseline_B": {"files_sha256": {}}}
        failed = [c["check"] for c in experiment.verify_freeze(freeze, experiment.ROOT, self.tmp / "b") if not c["ok"] and not c["check"].startswith("B baseline files")
                  and not c["check"].startswith("configuration_sha256")]
        self.assertEqual(failed, [])
        self.assertEqual(freeze["guard"]["guard_version"], "d-guard-7")
        self.assertEqual(freeze["guard"]["guard_sha256"], "b8020e167c04dc1211ce781ad3adafae397c544e66da7282f98e96beb59110cc")
        self.assertIn("Partial independence", freeze["independence"])

    def test_the_real_repository_freeze_covers_the_guard_and_the_protection_manifest(self):
        self.assertIn("rift_d/guard.py", experiment.COMPONENTS)
        self.assertIn("tests/data/protected_abc_sha256.json", experiment.COMPONENTS)
        self.assertIn("scripts/d_vs_b_analysis.py", experiment.COMPONENTS)


class SingleEvaluationTests(unittest.TestCase):
    """Orchestrator behaviour on isolated temporary registries and anchors (never the real ones, never the model)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.registry = self.tmp / "d_experiment" / "registry.jsonl"
        self.anchors = self.tmp / "anchors"
        self.freeze_path = self.tmp / "D_FREEZE.json"
        self.freeze_path.write_text(json.dumps({"guard": {"guard_sha256": "g"}, "configuration_sha256": "c"}), encoding="utf-8")

    def args(self, **over):
        base = dict(confirm_single_evaluation=True, freeze=self.freeze_path, registry=self.registry, anchor_dir=self.anchors,
                    baseline=self.tmp / "b", resume=False, source_root=self.tmp, output_dir=self.tmp / "out", gguf_path=None,
                    tokenizer_binary=None, expected_registry_head=None)
        base.update(over)
        return type("Args", (), base)()

    def append(self, event, **payload):
        return state.append_event(self.registry, state.anchor_paths(self.registry, self.anchors, experiment.EXPERIMENT_ID),
                                  experiment.EXPERIMENT_ID, {"event": event, **payload})

    def freeze_event(self):
        return self.append("freeze_written", freeze_sha256=experiment.lf_sha256(self.freeze_path), guard_sha256="g",
                           configuration_sha256="c")

    def start_event(self, **extra):
        return self.append("run_started", freeze_sha256=experiment.lf_sha256(self.freeze_path), guard_sha256="g",
                           configuration_sha256="c", resume=False, **extra)

    def test_run_requires_the_explicit_confirmation(self):
        with self.assertRaises(experiment.ExperimentError):
            experiment.command_run(self.args(confirm_single_evaluation=False))

    def test_run_refuses_a_freeze_that_does_not_verify(self):
        with patch.object(experiment, "verify_freeze", return_value=[{"check": "x", "ok": False, "detail": ""}]):
            with self.assertRaises(experiment.ExperimentError):
                experiment.command_run(self.args())

    def test_a_second_evaluation_is_refused(self):
        self.freeze_event()
        self.start_event()
        with patch.object(experiment, "verify_freeze", return_value=[]):
            with self.assertRaisesRegex(experiment.ExperimentError, "second evaluation"):
                experiment.command_run(self.args())

    def test_a_dirty_tree_is_refused(self):
        self.freeze_event()
        with patch.object(experiment, "verify_freeze", return_value=[]), patch.object(common, "dirty_files", return_value=["?? x.py"]):
            with self.assertRaisesRegex(experiment.ExperimentError, "not clean"):
                experiment.command_run(self.args())

    def test_offline_diagnostics_under_results_d_do_not_make_the_tree_dirty_but_other_files_do(self):
        with patch.object(common, "dirty_files", return_value=["?? results/d/", "?? scripts/x.py"]):
            self.assertEqual(experiment._dirty(), ["?? scripts/x.py"])

    def test_the_freeze_cannot_be_rewritten_once_the_evaluation_started(self):
        self.freeze_event()
        self.start_event()
        with self.assertRaises(experiment.ExperimentError):
            experiment.command_freeze(self.args())

    def test_analyze_needs_exactly_one_started_and_one_finished_evaluation(self):
        self.freeze_event()
        with patch.object(experiment, "verify_freeze", return_value=[]):
            with self.assertRaises(experiment.ExperimentError):
                experiment.command_analyze(self.args(comparison_dir=self.tmp / "c"))

    def test_analyze_detects_results_changed_after_registration(self):
        out = self.tmp / "out"
        out.mkdir()
        (out / "results.jsonl").write_text("a\n", encoding="utf-8")
        self.freeze_event()
        self.start_event()
        self.append("run_finished", freeze_sha256=experiment.lf_sha256(self.freeze_path), results_sha256="0" * 64)
        with patch.object(experiment, "verify_freeze", return_value=[]):
            with self.assertRaisesRegex(experiment.ExperimentError, "changed after"):
                experiment.command_analyze(self.args(comparison_dir=self.tmp / "c"))

    def test_the_cli_reports_errors_with_exit_code_2(self):
        with redirect_stderr(io.StringIO()):
            code = experiment.main(["run", "--source-root", str(self.tmp), "--freeze", str(self.freeze_path),
                                    "--registry", str(self.registry), "--anchor-dir", str(self.anchors)])
        self.assertEqual(code, 2)

    def test_the_experiment_never_names_the_test_split_and_does_not_edit_the_abc_modules(self):
        source = Path(experiment.__file__).read_text(encoding="utf-8") + Path(analysis.__file__).read_text(encoding="utf-8")
        self.assertNotIn("eval_test", source)
        self.assertNotIn('"test"', source)
        self.assertEqual(common.CONDITIONS, ("A", "B", "C"))


if __name__ == "__main__":
    unittest.main()
