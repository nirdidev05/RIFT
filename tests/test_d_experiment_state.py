"""State machine, write-ahead anchors, recovery, results validation and lock of the single D evaluation.

Only isolated temporary registries/anchors/outputs and dummy pipelines: no model, no real registry, no test split."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import d_experiment_state as state
from scripts import protocol_common as common
from scripts import run_condition_d_validation as runner
from scripts import run_d_experiment as experiment

FREEZE = {"guard": {"guard_sha256": "g" * 64}, "configuration_sha256": "c" * 64}
IDS = [f"val-{i:04d}" for i in range(experiment.QUERIES)]


def good_row(query_id: str) -> dict:
    return {"id": query_id, "reference_date": "2026-01-01", "error": None, "adapter_status": "ok", "schema_valid": True,
            "parsed_output": {"a": 1}, "guard_applied": True}


def lines(ids) -> str:
    return "".join(json.dumps(good_row(i), sort_keys=True) + "\n" for i in ids)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.registry = self.tmp / "d_experiment" / "registry.jsonl"
        self.anchor_dir = self.tmp / "home_anchors"
        self.freeze = self.tmp / "D_FREEZE.json"
        self.freeze.write_text(json.dumps(FREEZE), encoding="utf-8")
        self.fsha = experiment.lf_sha256(self.freeze)
        self.out = self.tmp / "out"

    @property
    def paths(self):
        return state.anchor_paths(self.registry, self.anchor_dir, experiment.EXPERIMENT_ID)

    def append(self, event, **extra):
        payload = {"event": event, **extra}
        if event in ("freeze_written", "run_started"):
            payload.update(freeze_sha256=self.fsha, guard_sha256="g" * 64, configuration_sha256="c" * 64)
        if event == "run_started":
            payload.setdefault("resume", False)
        if event == "run_finished":
            payload["freeze_sha256"] = self.fsha
        return state.append_event(self.registry, self.paths, experiment.EXPERIMENT_ID, payload)

    def check(self, **kw):
        return state.check_integrity(self.registry, self.paths, experiment.EXPERIMENT_ID, **kw)

    def recover(self, **kw):
        kw.setdefault("confirm", True)
        return state.recover(self.registry, self.paths, experiment.EXPERIMENT_ID, **kw)

    def events(self):
        return [e["payload"]["event"] for e in self.check(allow_soft=True)[0]]

    def args(self, **over):
        base = dict(confirm_single_evaluation=True, freeze=self.freeze, registry=self.registry, anchor_dir=self.anchor_dir,
                    baseline=self.tmp / "b", resume=False, restart_from_zero=False, source_root=self.tmp, output_dir=self.out,
                    gguf_path=None, tokenizer_binary=None, expected_registry_head=None, allow_historical_head=False,
                    file_only=False, confirm_recovery=True, reason="test")
        base.update(over)
        return type("Args", (), base)()

    def run_command(self, **over):
        """command_run with every external effect patched out: no preflight, no model, a clean tree, 150 known ids."""
        with patch.object(experiment, "verify_freeze", return_value=[]), patch.object(experiment, "_dirty", return_value=[]), \
                patch.object(experiment, "_expected_ids", return_value=list(IDS)), \
                patch("scripts.preflight_condition_d.run", return_value={"ok": True}):
            return experiment.command_run(self.args(**over))


class StateMachineTests(Base):
    def test_the_events_are_distinguished_and_the_states_follow_them(self):
        self.assertEqual(self.check()[1]["state"], "unfrozen")
        self.append("freeze_written")
        self.assertEqual(self.check()[1]["state"], "frozen")
        self.append("run_started")
        self.assertEqual(self.check()[1]["state"], "started")
        self.append("run_interrupted", reason="x")
        self.assertEqual(self.check()[1]["state"], "interrupted")
        self.append("run_started", resume=True)
        self.append("run_finished")
        self.assertEqual(self.check()[1]["state"], "finished")

    def test_unknown_and_contradictory_events_are_refused(self):
        with self.assertRaisesRegex(experiment.ExperimentError, "unknown event"):
            state.state_of([{"event": "run_failed"}])
        with self.assertRaisesRegex(experiment.ExperimentError, "without a frozen"):
            state.state_of([{"event": "run_started"}])
        with self.assertRaisesRegex(experiment.ExperimentError, "run_finished while"):
            state.state_of([{"event": "freeze_written"}, {"event": "run_finished"}])
        with self.assertRaisesRegex(experiment.ExperimentError, "freeze_written after run_started"):
            state.state_of([{"event": "freeze_written"}, {"event": "run_started"}, {"event": "freeze_written"}])
        with self.assertRaisesRegex(experiment.ExperimentError, "without an earlier run_started"):
            state.state_of([{"event": "freeze_written"}, {"event": "run_started", "resume": True}])
        with self.assertRaisesRegex(experiment.ExperimentError, "without an earlier run_started"):
            state.state_of([{"event": "freeze_written"}, {"event": "run_started", "restart_from_zero": True}])
        with self.assertRaisesRegex(experiment.ExperimentError, "both resume and restart"):
            state.state_of([{"event": "freeze_written"}, {"event": "run_started"},
                            {"event": "run_started", "resume": True, "restart_from_zero": True}])

    def test_nothing_but_an_administrative_recovery_may_follow_run_finished(self):
        self.append("freeze_written")
        self.append("run_started")
        self.append("run_finished")
        for event in ("run_started", "run_interrupted", "freeze_written", "run_finished"):
            with self.assertRaisesRegex(experiment.ExperimentError, "after run_finished"):
                self.append(event)
        self.append("anchor_recovery", classification="x")
        self.assertEqual(self.check()[1]["state"], "finished")

    def test_a_restart_from_zero_is_not_a_second_evaluation(self):
        self.append("freeze_written")
        self.append("run_started")
        self.append("run_interrupted")
        self.append("run_started", restart_from_zero=True)
        self.assertEqual(self.check()[1]["fresh_starts"], 1)

    def test_a_run_started_with_another_guard_or_configuration_is_refused(self):
        self.append("freeze_written")
        for key in ("guard_sha256", "configuration_sha256"):
            payload = {"event": "run_started", "freeze_sha256": self.fsha, "guard_sha256": "g" * 64,
                       "configuration_sha256": "c" * 64, "resume": False, key: "0" * 64}
            with self.assertRaisesRegex(experiment.ExperimentError, f"{key} differs"):
                state.append_event(self.registry, self.paths, experiment.EXPERIMENT_ID, payload)

    def test_the_guard_and_freeze_stay_traceable_in_every_start(self):
        self.append("freeze_written")
        self.append("run_started")
        started = [e["payload"] for e in self.check()[0] if e["payload"]["event"] == "run_started"][0]
        self.assertEqual((started["freeze_sha256"], started["guard_sha256"], started["configuration_sha256"]),
                         (self.fsha, "g" * 64, "c" * 64))


class AnchorHardFailureTests(Base):
    """Failures that are NEVER repaired by ``recover`` (S2/S4 and the earlier detections)."""

    def setUp(self):
        super().setUp()
        self.append("freeze_written")
        self.append("run_started")
        self.append("run_finished")

    def test_anchors_are_written_in_two_separate_places_and_agree(self):
        local, external = self.paths
        self.assertNotEqual(local.parent, external.parent)
        self.assertEqual(json.loads(local.read_text()), json.loads(external.read_text()))
        self.assertIsNone(json.loads(local.read_text())["pending"])

    def test_a_deleted_registry_is_refused_even_with_the_directory_removed(self):
        shutil.rmtree(self.registry.parent)
        with self.assertRaisesRegex(experiment.ExperimentError, "registry deleted"):
            self.check()

    def test_a_modified_registry_is_detected(self):
        text = self.registry.read_text().splitlines()
        text[1] = text[1].replace('"resume": false', '"resume": true')
        self.registry.write_text("\n".join(text) + "\n")
        with self.assertRaisesRegex(experiment.ExperimentError, "broken or was modified"):
            self.check()

    def test_a_registry_truncated_or_replaced_by_an_earlier_version_is_detected(self):
        text = self.registry.read_text().splitlines()
        self.registry.write_text("\n".join(text[:2]) + "\n")
        with self.assertRaisesRegex(experiment.ExperimentError, "truncated or replaced"):
            self.check()

    def test_a_deleted_terminal_event_is_detected(self):
        text = self.registry.read_text().splitlines()
        self.registry.write_text("\n".join(text[:-1]) + "\n")
        with self.assertRaises(experiment.ExperimentError):
            self.check()

    def test_a_registry_rewritten_as_another_valid_chain_is_detected(self):
        self.registry.unlink()
        for payload in ({"event": "freeze_written", "freeze_sha256": "x"}, {"event": "run_started", "resume": False},
                        {"event": "run_interrupted"}):
            common.registry_append(self.registry, payload)
        with self.assertRaises(experiment.ExperimentError):
            self.check()

    def test_one_old_anchor_is_refused_in_both_orders_and_recover_does_not_repair_it(self):
        old = [p.read_text() for p in self.paths]
        self.append("anchor_recovery", classification="x")  # makes the anchors move on
        for index in (0, 1):  # local old / external old
            current = [p.read_text() for p in self.paths]
            self.paths[index].write_text(old[index])
            with self.assertRaisesRegex(experiment.ExperimentError, "never announced"):
                self.check()
            with self.assertRaisesRegex(experiment.ExperimentError, "never announced"):
                self.recover()
            for p, text in zip(self.paths, current):
                p.write_text(text)
        self.check()

    def test_both_anchors_restored_old_with_the_registry_intact_is_now_detected(self):
        old = [p.read_text() for p in self.paths]
        self.append("anchor_recovery", classification="x")
        for p, text in zip(self.paths, old):
            p.write_text(text)
        with self.assertRaisesRegex(experiment.ExperimentError, "never announced"):
            self.check()

    def test_a_missing_anchor_after_the_start_is_refused_and_not_repairable(self):
        self.paths[1].unlink()
        with self.assertRaisesRegex(experiment.ExperimentError, "anchor.*missing"):
            self.check()
        with self.assertRaises(experiment.ExperimentError):
            self.recover()

    def test_an_edited_anchor_is_refused(self):
        data = json.loads(self.paths[0].read_text())
        data["count"] = 1
        self.paths[0].write_text(json.dumps(data))
        with self.assertRaisesRegex(experiment.ExperimentError, "corrupted"):
            self.check()

    def test_a_registry_extended_outside_the_tool_is_refused(self):
        common.registry_append(self.registry, {"event": "anchor_recovery", "classification": "forged"})
        with self.assertRaisesRegex(experiment.ExperimentError, "never announced"):
            self.check()


class WriteAheadCrashTests(Base):
    """S2 and S4: a crash at EVERY point of the announce / record / confirm sequence."""

    def setUp(self):
        super().setUp()
        self.append("freeze_written")

    def crash(self, where):
        real_write, real_append = state._durable_write, common.registry_append
        counter = {"n": 0}

        def write(path, payload):
            counter["n"] += 1
            if where == f"write{counter['n']}":
                raise KeyboardInterrupt(f"crash at {where}")
            return real_write(path, payload)

        def append(path, payload):
            if where == "append":
                raise KeyboardInterrupt("crash before the registry append")
            return real_append(path, payload)

        with patch.object(state, "_durable_write", write), patch.object(common, "registry_append", append):
            with self.assertRaises(KeyboardInterrupt):
                self.append("run_started")

    def test_a_crash_before_anything_is_written_leaves_no_trace(self):
        self.crash("write1")
        self.assertEqual(self.check()[1]["state"], "frozen")
        self.assertEqual(self.events(), ["freeze_written"])

    def test_every_later_crash_point_is_a_refused_disagreement_that_names_the_cause(self):
        findings = {"write2": "disagree", "append": "absent from the registry", "write3": "not confirmed", "write4": "disagree"}
        for where, text in findings.items():
            with self.subTest(where=where):
                self.setUp()
                self.crash(where)
                with self.assertRaises(state.AnchorDisagreement) as caught:
                    self.check()
                self.assertIn(text, str(caught.exception))
                with self.assertRaises(state.AnchorDisagreement):
                    self.append("run_interrupted")  # no new transition until the repair

    def test_recover_repairs_without_rewriting_history_and_archives_what_it_replaces(self):
        for where, landed in (("write2", False), ("append", False), ("write3", True), ("write4", True)):
            with self.subTest(where=where):
                self.setUp()
                self.crash(where)
                before_registry = self.registry.read_text().splitlines() if self.registry.exists() else []
                result = self.recover(reason="crash test")
                after = self.registry.read_text().splitlines()
                self.assertEqual(after[:len(before_registry)], before_registry)  # nothing rewritten
                self.assertEqual(len(after), len(before_registry) + 1)
                recovery = json.loads(after[-1])["payload"]
                self.assertEqual(recovery["event"], "anchor_recovery")
                self.assertEqual(recovery["reason"], "crash test")
                self.assertTrue(recovery["findings"])
                self.assertEqual(bool(recovery["announced_events_not_landed"]), not landed)
                self.assertTrue(result["recovered"])
                self.assertEqual(json.loads(self.paths[0].read_text()), json.loads(self.paths[1].read_text()))
                archives = list(self.paths[0].parent.glob("anchor.json.superseded-*")) + list(self.anchor_dir.glob("*.superseded-*"))
                self.assertTrue(archives)  # the replaced anchors are kept
                self.check()  # consistent again, strict mode

    def test_a_landed_run_started_is_adopted_and_a_lost_one_is_reported(self):
        self.crash("write3")
        self.recover()
        self.assertEqual(self.check()[1]["state"], "started")
        self.setUp()
        self.crash("append")
        self.recover()
        self.assertEqual(self.check()[1]["state"], "frozen")  # the start never happened: the model was never called

    def test_a_lost_run_started_is_not_repaired_if_the_output_directory_is_not_empty(self):
        self.crash("append")
        self.out.mkdir()
        (self.out / "run_manifest.json").write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(experiment.ExperimentError, "may have run"):
            self.recover(output_dir=self.out)
        self.assertEqual(self.events(), ["freeze_written"])

    def test_recover_needs_explicit_confirmation_and_does_nothing_when_consistent(self):
        with self.assertRaisesRegex(experiment.ExperimentError, "confirm-recovery"):
            self.recover(confirm=False)
        self.assertFalse(self.recover()["recovered"])
        self.assertEqual(self.events(), ["freeze_written"])

    def test_a_registry_truncated_back_after_an_announcement_is_a_reported_disagreement_not_silent(self):
        self.append("run_started")
        text = self.registry.read_text().splitlines()
        # simulate: run_started announced, landed, then the registry cut back and the CONFIRMED anchors lost to a restore
        self.registry.write_text(text[0] + "\n")
        with self.assertRaisesRegex(experiment.ExperimentError, "truncated or replaced"):
            self.check()

    def test_the_anchor_files_are_replaced_atomically_and_never_left_half_written(self):
        leftovers = list(self.paths[0].parent.glob(".*tmp")) + list(self.anchor_dir.glob(".*tmp"))
        self.assertEqual(leftovers, [])


class ExpectedHeadTests(Base):
    def setUp(self):
        super().setUp()
        self.e0 = self.append("freeze_written")["entry_sha256"]
        self.e1 = self.append("run_started")["entry_sha256"]

    def test_the_current_head_is_accepted(self):
        _, info = self.check(expected_head=self.e1)
        self.assertEqual(info["head_position"], {"index": 1, "entries_after": 0})

    def test_a_historical_head_of_the_valid_chain_is_refused_unless_explicitly_allowed_and_is_reported(self):
        with self.assertRaisesRegex(experiment.ExperimentError, "HISTORICAL"):
            self.check(expected_head=self.e0)
        _, info = self.check(expected_head=self.e0, allow_historical_head=True)
        self.assertEqual(info["head_position"], {"index": 0, "entries_after": 1})

    def test_an_unknown_head_is_refused_even_when_historical_is_allowed(self):
        with self.assertRaisesRegex(experiment.ExperimentError, "not in the registry chain"):
            self.check(expected_head="0" * 64, allow_historical_head=True)

    def test_a_registry_restored_to_an_older_state_loses_the_recorded_head(self):
        text = self.registry.read_text().splitlines()
        self.registry.write_text(text[0] + "\n")
        for p in self.paths:
            p.unlink()  # a restore of everything local: only the head recorded elsewhere remains
        with self.assertRaisesRegex(experiment.ExperimentError, "not in the registry chain"):
            self.check(expected_head=self.e1)

    def test_a_modified_chain_is_refused_before_the_head_is_compared(self):
        self.registry.write_text(self.registry.read_text().replace('"resume": false', '"resume": true'))
        with self.assertRaisesRegex(experiment.ExperimentError, "modified"):
            self.check(expected_head=self.e1)

    def test_a_missing_registry_with_an_expected_head_is_refused(self):
        self.registry.unlink()
        for p in self.paths:
            p.unlink()
        with self.assertRaisesRegex(experiment.ExperimentError, "registry is missing"):
            self.check(expected_head=self.e1)

    def test_the_cli_flag_goes_through_the_orchestrator(self):
        experiment._integrity(self.args(expected_registry_head=self.e1))
        with self.assertRaises(experiment.ExperimentError):
            experiment._integrity(self.args(expected_registry_head=self.e0))
        experiment._integrity(self.args(expected_registry_head=self.e0, allow_historical_head=True))


class TailRecoveryTests(Base):
    def setUp(self):
        super().setUp()
        self.out.mkdir()
        self.results = self.out / "results.jsonl"

    def test_a_partial_final_line_is_identified_at_every_cut_position_and_never_read_as_a_result(self):
        whole = lines(IDS[:3])
        last = json.dumps(good_row(IDS[3]), sort_keys=True)
        for cut in (1, 2, 17, len(last) // 2, len(last) - 2, len(last) - 1):
            with self.subTest(cut=cut):
                self.results.write_text(whole + last[:cut], encoding="utf-8")
                rows, torn = experiment.read_results(self.results)
                self.assertEqual([r["id"] for r in rows], IDS[:3])
                self.assertEqual(torn["kind"], "partial")
                self.assertEqual(torn["bytes"], last[:cut].encode())

    def test_recovery_quarantines_the_exact_bytes_then_cuts_back_to_the_valid_prefix(self):
        whole = lines(IDS[:3])
        tail = json.dumps(good_row(IDS[3]), sort_keys=True)[:25]
        self.results.write_text(whole + tail, encoding="utf-8")
        plan = experiment.plan_tail_recovery(self.results)
        self.assertEqual(plan["kind"], "partial")
        experiment.apply_tail_recovery(self.results, plan)
        self.assertEqual(self.results.read_text(), whole)
        self.assertEqual((self.out / plan["quarantine_file"]).read_bytes(), tail.encode())
        self.assertIsNone(experiment.plan_tail_recovery(self.results))

    def test_a_whole_row_missing_only_its_newline_is_kept_and_terminated(self):
        row = json.dumps(good_row(IDS[3]), sort_keys=True)
        self.results.write_text(lines(IDS[:3]) + row, encoding="utf-8")
        plan = experiment.plan_tail_recovery(self.results)
        self.assertEqual(plan["kind"], "unterminated_valid")
        experiment.apply_tail_recovery(self.results, plan)
        self.assertEqual([r["id"] for r in experiment.read_results(self.results)[0]], IDS[:4])
        self.assertEqual(list(self.out.glob("*.tail-*")), [])

    def test_a_clean_file_and_an_empty_file_need_no_recovery(self):
        self.results.write_text(lines(IDS[:3]), encoding="utf-8")
        self.assertIsNone(experiment.plan_tail_recovery(self.results))
        self.results.write_text("", encoding="utf-8")
        self.assertIsNone(experiment.plan_tail_recovery(self.results))

    def test_corruption_in_the_middle_is_refused_and_never_recovered(self):
        good = lines(IDS[:3]).splitlines()
        cases = {"garbage line": [good[0], "not json", good[1]], "blank line": [good[0], "", good[1]],
                 "no id": [good[0], '{"x":1}', good[1]], "a bad last line WITH a newline": [good[0], good[1], "{broken"]}
        for label, rows in cases.items():
            with self.subTest(label):
                self.results.write_text("\n".join(rows) + "\n", encoding="utf-8")
                with self.assertRaises(experiment.ExperimentError):
                    experiment.plan_tail_recovery(self.results)

    def test_a_changed_tail_or_an_existing_quarantine_with_other_bytes_is_refused(self):
        self.results.write_text(lines(IDS[:2]) + '{"id": "val-00', encoding="utf-8")
        plan = experiment.plan_tail_recovery(self.results)
        self.results.write_text(lines(IDS[:2]) + '{"id": "val-01', encoding="utf-8")
        with self.assertRaisesRegex(experiment.ExperimentError, "not the one that was planned"):
            experiment.apply_tail_recovery(self.results, plan)
        self.results.write_text(lines(IDS[:2]) + '{"id": "val-00', encoding="utf-8")
        (self.out / plan["quarantine_file"]).write_bytes(b"other")
        with self.assertRaisesRegex(experiment.ExperimentError, "never overwritten"):
            experiment.apply_tail_recovery(self.results, plan)

    def test_the_resume_records_the_recovery_in_the_registry_and_keeps_the_bytes(self):
        self.append("freeze_written")
        self.append("run_started")
        tail = json.dumps(good_row(IDS[40]), sort_keys=True)[:30]
        (self.out / "run_manifest.json").write_text(json.dumps({"guard_sha256": "g" * 64, "experiment_id": experiment.EXPERIMENT_ID}))
        self.results.write_text(lines(IDS[:40]) + tail, encoding="utf-8")
        seen = {}

        def child(*a, **k):
            seen["clean_at_start"] = experiment.plan_tail_recovery(self.results) is None
            with self.results.open("a", encoding="utf-8") as stream:
                stream.write(lines(IDS[40:]))
            return 0

        with patch("scripts.run_protocol.run_child", side_effect=child):
            self.assertEqual(self.run_command(resume=True), 0)
        self.assertTrue(seen["clean_at_start"])
        started = [e["payload"] for e in self.check()[0] if e["payload"]["event"] == "run_started"][-1]
        self.assertEqual(started["tail_recovery"]["tail_bytes"], len(tail))
        self.assertEqual(next(self.out.glob("results.jsonl.tail-*")).read_bytes(), tail.encode())
        self.assertEqual(self.check()[1]["state"], "finished")

    def test_a_resume_over_corrupted_or_unsound_results_is_refused_before_any_event(self):
        self.append("freeze_written")
        self.append("run_started")
        (self.out / "run_manifest.json").write_text(json.dumps({"guard_sha256": "g" * 64, "experiment_id": experiment.EXPERIMENT_ID}))
        for label, content in {"middle corruption": lines(IDS[:2]) + "garbage\n" + lines(IDS[2:4]),
                               "duplicates": lines(IDS[:3] + IDS[:1]), "unknown id": lines(["zzz"] + IDS[:2])}.items():
            with self.subTest(label):
                self.results.write_text(content, encoding="utf-8")
                before = self.registry.read_text()
                with self.assertRaises(experiment.ExperimentError):
                    self.run_command(resume=True)
                self.assertEqual(self.registry.read_text(), before)


class ResultsValidationTests(Base):
    """S7: run_finished needs EXACTLY the 150 expected, distinct, valid results."""

    def setUp(self):
        super().setUp()
        self.out.mkdir()
        self.results = self.out / "results.jsonl"

    def problems(self, content):
        self.results.write_text(content, encoding="utf-8")
        return experiment.results_problems(self.out, IDS, final=True)

    def test_an_exactly_conforming_set_is_accepted(self):
        self.assertEqual(self.problems(lines(IDS)), [])

    def test_150_lines_with_duplicates_are_refused(self):
        found = self.problems(lines(IDS[:149] + [IDS[0]]))
        self.assertTrue(any("duplicated" in p for p in found) and any("missing" in p for p in found), found)

    def test_149_unique_identifiers_are_refused(self):
        self.assertTrue(any("missing" in p for p in self.problems(lines(IDS[:149]))))

    def test_an_unknown_identifier_is_refused(self):
        found = self.problems(lines(IDS[:149] + ["not-a-validation-id"]))
        self.assertTrue(any("outside the validation set" in p for p in found) and any("missing" in p for p in found), found)

    def test_a_missing_identifier_and_an_extra_row_are_refused(self):
        self.assertTrue(any("missing" in p for p in self.problems(lines(IDS[1:]))))
        self.assertTrue(self.problems(lines(IDS) + lines(["extra-id"])))

    def test_an_invalid_result_is_refused(self):
        bad = lambda **kw: lines(IDS[1:]) + json.dumps({**good_row(IDS[0]), **kw}) + "\n"  # noqa: E731
        for label, content in {"missing field": lines(IDS[1:]) + json.dumps({"id": IDS[0]}) + "\n",
                               "guard_applied not boolean": bad(guard_applied="yes"),
                               "parsed_output of the wrong type": bad(parsed_output=[1]),
                               "error of the wrong type": bad(error=3),
                               "guard applied without output": bad(parsed_output=None)}.items():
            with self.subTest(label):
                self.assertTrue(any("invalid" in p for p in self.problems(content)), label)

    def test_a_model_failure_row_is_a_valid_result_not_a_partial_one(self):
        failure = {**good_row(IDS[0]), "error": "adapter_timeout", "parsed_output": None, "guard_applied": False}
        self.assertEqual(self.problems(lines(IDS[1:]) + json.dumps(failure) + "\n"), [])

    def test_a_partial_last_line_or_a_missing_file_is_a_problem(self):
        self.assertTrue(any("incomplete line" in p for p in self.problems(lines(IDS[:149]) + '{"id": "val')))
        self.results.unlink()
        self.assertEqual(experiment.results_problems(self.out, IDS, final=True), ["results.jsonl is missing"])

    def test_the_orchestrator_writes_run_interrupted_with_the_reasons_and_keeps_the_outputs(self):
        self.append("freeze_written")
        cases = {"duplicates": lines(IDS[:149] + [IDS[0]]), "149 ids": lines(IDS[:149]), "unknown": lines(IDS[:149] + ["zzz"])}
        for label, content in cases.items():
            with self.subTest(label):
                self.setUp()
                self.append("freeze_written")

                def child(*a, **k):
                    self.out.mkdir(parents=True, exist_ok=True)
                    (self.out / "results.jsonl").write_text(content, encoding="utf-8")
                    (self.out / "run_manifest.json").write_text("{}", encoding="utf-8")
                    return 0

                with patch("scripts.run_protocol.run_child", side_effect=child), patch("sys.stderr"):
                    self.assertEqual(self.run_command(), 1)
                self.assertEqual(self.check()[1]["state"], "interrupted")
                last = self.check()[0][-1]["payload"]
                self.assertEqual(last["event"], "run_interrupted")
                self.assertTrue(last["problems"])
                self.assertTrue((self.out / "results.jsonl").is_file())  # kept for diagnosis

    def test_a_conforming_run_is_finished_once_and_for_all(self):
        self.append("freeze_written")

        def child(*a, **k):
            self.out.mkdir(parents=True, exist_ok=True)
            (self.out / "results.jsonl").write_text(lines(IDS), encoding="utf-8")
            (self.out / "run_manifest.json").write_text("{}", encoding="utf-8")
            return 0

        with patch("scripts.run_protocol.run_child", side_effect=child):
            self.assertEqual(self.run_command(), 0)
        finished = self.check()[0][-1]["payload"]
        self.assertEqual((finished["event"], finished["result_rows"], finished["distinct_ids"]), ("run_finished", 150, 150))
        for kwargs in ({}, {"resume": True}, {"restart_from_zero": True}):
            with self.assertRaisesRegex(experiment.ExperimentError, "finished"):
                self.run_command(**kwargs)

    def test_the_analysis_refuses_registered_results_that_are_not_a_valid_evaluation(self):
        self.append("freeze_written")
        self.append("run_started")
        self.out.mkdir(exist_ok=True)
        self.results.write_text(lines(IDS[:149] + [IDS[0]]), encoding="utf-8")
        self.append("run_finished", results_sha256=experiment.lf_sha256(self.results))
        with patch.object(experiment, "verify_freeze", return_value=[]), patch.object(experiment, "_expected_ids", return_value=list(IDS)):
            with self.assertRaisesRegex(experiment.ExperimentError, "not a valid evaluation"):
                experiment.command_analyze(self.args(comparison_dir=self.tmp / "c"))


class ResumeRestartTests(Base):
    def interrupted(self, manifest=True, rows=40):
        self.append("freeze_written")
        self.append("run_started")
        self.out.mkdir(parents=True, exist_ok=True)
        if manifest:
            (self.out / "run_manifest.json").write_text(json.dumps({"guard_sha256": "g" * 64, "experiment_id": experiment.EXPERIMENT_ID}))
        if rows:
            (self.out / "results.jsonl").write_text(lines(IDS[:rows]), encoding="utf-8")

    def finish_child(self):
        def child(*a, **k):
            (self.out / "results.jsonl").write_text(lines(IDS), encoding="utf-8")
            (self.out / "run_manifest.json").write_text("{}", encoding="utf-8")
            return 0
        return child

    def test_resume_is_refused_after_run_finished_whatever_the_outputs(self):
        self.append("freeze_written")
        self.append("run_started")
        self.append("run_finished")
        for outputs in ("missing", "incomplete"):
            if outputs == "incomplete":
                self.out.mkdir(parents=True)
                (self.out / "results.jsonl").write_text(lines(IDS[:3]), encoding="utf-8")
            with self.assertRaisesRegex(experiment.ExperimentError, "finished"):
                self.run_command(resume=True)

    def test_resume_without_a_start_or_on_an_empty_registry_is_refused(self):
        with self.assertRaises(experiment.ExperimentError):
            self.run_command(resume=True)
        self.append("freeze_written")
        with self.assertRaisesRegex(experiment.ExperimentError, "nothing to resume"):
            self.run_command(resume=True)

    def test_a_fresh_run_after_a_start_is_refused_even_if_interrupted(self):
        self.interrupted()
        self.append("run_interrupted", reason="x")
        with self.assertRaisesRegex(experiment.ExperimentError, "second evaluation"):
            self.run_command()

    def test_resume_is_accepted_after_a_real_interruption_and_completes_once(self):
        self.interrupted()
        self.append("run_interrupted", reason="x")
        with patch("scripts.run_protocol.run_child", side_effect=self.finish_child()) as child:
            self.assertEqual(self.run_command(resume=True), 0)
        self.assertEqual(child.call_count, 1)
        self.assertEqual(self.check()[1]["state"], "finished")
        with self.assertRaisesRegex(experiment.ExperimentError, "finished"):
            self.run_command(resume=True)

    def test_resume_after_a_crash_without_terminal_event_is_accepted(self):
        self.interrupted()
        self.assertEqual(self.check()[1]["state"], "started")
        with patch("scripts.run_protocol.run_child", return_value=1):
            self.assertEqual(self.run_command(resume=True), 1)
        self.assertEqual(self.check()[1]["state"], "interrupted")

    def test_resume_with_a_manifest_of_another_guard_or_without_manifest_is_refused(self):
        self.interrupted()
        (self.out / "run_manifest.json").write_text(json.dumps({"guard_sha256": "0" * 64, "experiment_id": experiment.EXPERIMENT_ID}))
        with self.assertRaisesRegex(experiment.ExperimentError, "another Guard"):
            self.run_command(resume=True)
        (self.out / "run_manifest.json").unlink()
        with self.assertRaisesRegex(experiment.ExperimentError, "no run_manifest"):
            self.run_command(resume=True)

    def test_a_changed_freeze_file_or_guard_forbids_any_run_or_resume(self):
        self.interrupted()
        self.freeze.write_text(json.dumps({**FREEZE, "configuration_sha256": "d" * 64}), encoding="utf-8")
        with self.assertRaisesRegex(experiment.ExperimentError, "differs from the freeze registered"):
            self.run_command(resume=True)
        self.freeze.write_text(json.dumps({"guard": {"guard_sha256": "0" * 64}, "configuration_sha256": "c" * 64}), encoding="utf-8")
        with self.assertRaisesRegex(experiment.ExperimentError, "differs from the freeze registered"):
            self.run_command(resume=True)

    def test_restart_from_zero_only_when_the_interrupted_run_produced_nothing(self):
        self.append("freeze_written")
        with self.assertRaisesRegex(experiment.ExperimentError, "nothing was started"):
            self.run_command(restart_from_zero=True)
        self.append("run_started")
        self.append("run_interrupted", reason="ollama not running")
        with patch("scripts.run_protocol.run_child", side_effect=self.finish_child_fresh()):
            self.assertEqual(self.run_command(restart_from_zero=True), 0)
        info = self.check()[1]
        self.assertEqual((info["state"], info["fresh_starts"]), ("finished", 1))

    def test_restart_from_zero_is_refused_if_the_interrupted_run_produced_a_manifest_or_results(self):
        self.interrupted(manifest=True, rows=0)
        with self.assertRaisesRegex(experiment.ExperimentError, "use --resume"):
            self.run_command(restart_from_zero=True)

    def test_resume_and_restart_are_exclusive(self):
        with self.assertRaisesRegex(experiment.ExperimentError, "exclusive"):
            self.run_command(resume=True, restart_from_zero=True)

    def test_a_fresh_run_is_recorded_as_start_then_finish(self):
        self.append("freeze_written")
        with patch("scripts.run_protocol.run_child", side_effect=self.finish_child_fresh()):
            self.assertEqual(self.run_command(), 0)
        self.assertEqual(self.events(), ["freeze_written", "run_started", "run_finished"])

    def finish_child_fresh(self):
        def child(*a, **k):
            self.out.mkdir(parents=True, exist_ok=True)
            (self.out / "results.jsonl").write_text(lines(IDS), encoding="utf-8")
            (self.out / "run_manifest.json").write_text("{}", encoding="utf-8")
            return 0
        return child

    def test_an_exception_during_the_run_is_recorded_as_an_interruption(self):
        self.append("freeze_written")
        with patch("scripts.run_protocol.run_child", side_effect=KeyboardInterrupt()):
            with self.assertRaises(KeyboardInterrupt):
                self.run_command()
        self.assertEqual(self.check()[1]["state"], "interrupted")

    def test_a_deleted_registry_blocks_a_new_run_through_the_anchor(self):
        self.append("freeze_written")
        self.append("run_started")
        self.registry.unlink()
        with self.assertRaisesRegex(experiment.ExperimentError, "registry deleted"):
            self.run_command()

    def test_a_response_received_but_not_recorded_is_replayed_once_and_nothing_else(self):
        """S5: results already recorded are not replayed, a query without a recorded result may be, nothing is counted twice."""
        records = [{"id": i, "text": "t", "reference_date": "2026-01-01"} for i in IDS[:5]]
        calls = []

        class Pipeline:
            def __init__(self, crash_at):
                self.crash_at = crash_at

            def run(self, text, *, experiment_id, query_id, reference_date):
                calls.append(query_id)
                if query_id == self.crash_at:
                    raise KeyboardInterrupt("killed after the model answered, before the row is written")
                return query_id

        results = self.tmp / "r" / "results.jsonl"
        with patch.object(runner, "outcome_row", lambda record, result=None, error=None: good_row(record["id"])):
            with self.assertRaises(KeyboardInterrupt):
                runner.run_queries(Pipeline(IDS[2]), records, experiment_id="x", results_path=results, resume=False, log=lambda *_: None)
            self.assertEqual([json.loads(x)["id"] for x in results.read_text().splitlines()], IDS[:2])
            calls.clear()
            runner.run_queries(Pipeline(None), records, experiment_id="x", results_path=results, resume=True, log=lambda *_: None)
        recorded = [json.loads(x)["id"] for x in results.read_text().splitlines()]
        self.assertEqual(calls, IDS[2:5])           # only the unrecorded queries are called again
        self.assertEqual(recorded, IDS[:5])         # each id exactly once
        self.assertEqual(len(recorded), len(set(recorded)))


class AttemptTraceTests(Base):
    """S8: a freeze is never written over the traces of an earlier attempt."""

    def freeze_command(self, **over):
        with patch.object(experiment, "build_freeze", return_value={"freeze_version": 3, "guard": FREEZE["guard"],
                                                                       "configuration_sha256": "c" * 64}):
            return experiment.command_freeze(self.args(**over))

    def test_nothing_is_frozen_when_the_output_directory_holds_traces_and_the_registry_is_absent(self):
        self.out.mkdir()
        (self.out / "results.jsonl").write_text(lines(IDS[:3]), encoding="utf-8")
        before = self.freeze.read_text()
        with self.assertRaisesRegex(experiment.ExperimentError, "traces of an earlier attempt"):
            self.freeze_command()
        self.assertEqual(self.freeze.read_text(), before)
        self.assertFalse(self.registry.exists())
        self.assertEqual(list(self.tmp.glob("D_FREEZE.v*.json")), [])
        self.assertEqual((self.out / "results.jsonl").read_text(), lines(IDS[:3]))  # nothing reset

    def test_every_kind_of_trace_counts(self):
        for name in ("run_manifest.json", "adapter_traces", "context_checks.jsonl", "summary.json"):
            with self.subTest(name):
                self.setUp()
                self.out.mkdir()
                target = self.out / name
                target.mkdir() if name == "adapter_traces" else target.write_text("x")
                with self.assertRaises(experiment.ExperimentError):
                    self.freeze_command()

    def test_register_and_a_fresh_run_refuse_the_same_inconsistency(self):
        self.out.mkdir()
        (self.out / "run_manifest.json").write_text("{}", encoding="utf-8")
        with patch.object(experiment, "verify_freeze", return_value=[]):
            with self.assertRaisesRegex(experiment.ExperimentError, "traces of an earlier attempt"):
                experiment.command_register(self.args())
        self.setUp()
        self.append("freeze_written")
        self.out.mkdir()
        (self.out / "results.jsonl").write_text("{}\n", encoding="utf-8")
        with self.assertRaisesRegex(experiment.ExperimentError, "already holds"):
            self.run_command()

    def test_an_empty_or_absent_output_directory_allows_the_freeze(self):
        self.freeze_command()
        self.assertEqual(self.check()[1]["state"], "frozen")
        self.out.mkdir()
        self.freeze_command()

    def test_file_only_writes_the_freeze_without_touching_the_registry_until_register(self):
        self.freeze.write_text(json.dumps({"freeze_version": 2, "guard": FREEZE["guard"]}), encoding="utf-8")
        with patch.object(experiment, "build_freeze", return_value={"freeze_version": 3, "guard": FREEZE["guard"],
                                                                       "configuration_sha256": "c" * 64}):
            experiment.command_freeze(self.args(file_only=True))
        self.assertFalse(self.registry.exists())
        self.assertEqual(json.loads((self.tmp / "D_FREEZE.v2.json").read_text())["freeze_version"], 2)
        with patch.object(experiment, "verify_freeze", return_value=[]):
            experiment.command_register(self.args())
            self.assertEqual(self.check()[1]["state"], "frozen")
            before = self.registry.read_text()
            experiment.command_register(self.args())  # idempotent
            self.assertEqual(self.registry.read_text(), before)

    def test_a_refreeze_archives_the_previous_manifest_keeps_the_guard_and_chains_the_history(self):
        old = {"freeze_version": 2, "guard": FREEZE["guard"], "git_head_at_freeze": "abc", "configuration_sha256": "o" * 64,
               "supersedes": {"freeze_version": 1, "archived_as": "D_FREEZE.v1.json"}}
        self.freeze.write_text(json.dumps(old), encoding="utf-8")
        with patch.object(experiment, "build_freeze", return_value={"freeze_version": 3, "guard": FREEZE["guard"],
                                                                       "configuration_sha256": "c" * 64}) as build:
            experiment.command_freeze(self.args())
        self.assertEqual(json.loads((self.tmp / "D_FREEZE.v2.json").read_text()), old)
        supersedes = build.call_args.args[2]
        self.assertEqual((supersedes["archived_as"], supersedes["earlier"]["archived_as"]), ("D_FREEZE.v2.json", "D_FREEZE.v1.json"))
        self.assertEqual(supersedes["guard_sha256"], "g" * 64)

    def test_a_refreeze_with_another_guard_or_over_another_archive_is_refused(self):
        self.freeze.write_text(json.dumps({"freeze_version": 2, "guard": {"guard_sha256": "g" * 64}}), encoding="utf-8")
        with patch.object(experiment, "build_freeze", return_value={"freeze_version": 3, "guard": {"guard_sha256": "0" * 64}}):
            with self.assertRaisesRegex(experiment.ExperimentError, "may not change"):
                experiment.command_freeze(self.args())
        (self.tmp / "D_FREEZE.v2.json").write_text("other", encoding="utf-8")
        with patch.object(experiment, "build_freeze", return_value={"freeze_version": 3, "guard": {"guard_sha256": "g" * 64}}):
            with self.assertRaisesRegex(experiment.ExperimentError, "never overwritten"):
                experiment.command_freeze(self.args())

    def test_the_real_freeze_configuration_hash_covers_the_registry_protocol_and_components(self):
        freeze = json.loads((experiment.ROOT / "D_FREEZE.json").read_text(encoding="utf-8"))
        self.assertEqual(freeze["configuration_sha256"], experiment.configuration_sha256(freeze))
        self.assertEqual(freeze["registry_protocol"], state.PROTOCOL)
        self.assertEqual(freeze["freeze_version"], experiment.FREEZE_VERSION)
        self.assertIn("scripts/d_experiment_state.py", freeze["components_sha256"])
        changed = {**freeze, "components_sha256": {**freeze["components_sha256"], "rift_d/guard.py": "0" * 64}}
        self.assertNotEqual(experiment.configuration_sha256(changed), freeze["configuration_sha256"])


HOLDER = textwrap.dedent("""
    import sys, time
    sys.path.insert(0, {root!r})
    from pathlib import Path
    from scripts import d_experiment_state as state
    with state.experiment_lock(Path({registry!r})):
        print("LOCKED", flush=True)
        sys.stdin.read()
""")


class LockTests(Base):
    def holder(self):
        proc = subprocess.Popen([sys.executable, "-B", "-c", HOLDER.format(root=str(ROOT), registry=str(self.registry))],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (proc.poll() is None) and proc.kill())
        self.assertEqual(proc.stdout.readline().strip(), "LOCKED")
        return proc

    def test_a_second_acquisition_in_the_same_process_is_refused_and_the_lock_is_released_afterwards(self):
        with state.experiment_lock(self.registry):
            with self.assertRaisesRegex(experiment.ExperimentError, "holds the lock"):
                with state.experiment_lock(self.registry):
                    pass
        with state.experiment_lock(self.registry):
            pass

    def test_the_lock_is_released_when_the_body_raises(self):
        with self.assertRaises(RuntimeError):
            with state.experiment_lock(self.registry):
                raise RuntimeError("boom")
        with state.experiment_lock(self.registry):
            pass

    def test_a_second_real_process_cannot_run_freeze_resume_or_recover_while_the_first_holds_the_lock(self):
        self.append("freeze_written")
        self.append("run_started")
        before = self.registry.read_text()
        proc = self.holder()
        with patch.object(experiment, "verify_freeze", return_value=[]), patch("scripts.run_protocol.run_child") as child:
            for call in (lambda: self.run_command(), lambda: self.run_command(resume=True),
                         lambda: experiment.command_freeze(self.args()), lambda: experiment.command_recover(self.args())):
                with self.assertRaisesRegex(experiment.ExperimentError, "holds the lock"):
                    call()
            child.assert_not_called()
        self.assertEqual(self.registry.read_text(), before)
        proc.stdin.close()
        proc.wait(timeout=10)

    def test_a_lock_left_by_a_killed_process_is_not_stale(self):
        proc = self.holder()
        with self.assertRaises(experiment.ExperimentError):
            with state.experiment_lock(self.registry):
                pass
        proc.kill()
        proc.wait(timeout=10)
        with state.experiment_lock(self.registry):  # the OS released it with the process
            pass

    def test_two_real_processes_racing_for_the_start_cannot_both_start(self):
        """Both processes try to register run_started under the lock; the second one finds the state already moved on."""
        self.append("freeze_written")
        script = textwrap.dedent(f"""
            import sys, json
            sys.path.insert(0, {str(ROOT)!r})
            from pathlib import Path
            from scripts import d_experiment_state as state
            registry = Path({str(self.registry)!r}); eid = {experiment.EXPERIMENT_ID!r}
            paths = state.anchor_paths(registry, Path({str(self.anchor_dir)!r}), eid)
            payload = {{"event": "run_started", "freeze_sha256": {self.fsha!r}, "guard_sha256": "g"*64,
                        "configuration_sha256": "c"*64, "resume": False}}
            try:
                with state.experiment_lock(registry):
                    state.append_event(registry, paths, eid, payload)
                print("STARTED")
            except Exception as exc:
                print("REFUSED", type(exc).__name__)
        """)
        procs = [subprocess.Popen([sys.executable, "-B", "-c", script], stdout=subprocess.PIPE, text=True) for _ in range(2)]
        outputs = sorted(p.communicate(timeout=60)[0].split()[0] for p in procs)
        self.assertEqual(outputs, ["REFUSED", "STARTED"])
        self.assertEqual(self.events().count("run_started"), 1)


if __name__ == "__main__":
    unittest.main()
