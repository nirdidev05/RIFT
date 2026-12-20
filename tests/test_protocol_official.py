"""Official consolidation: provenance, completeness, simulated runs, mixed protocols. Synthetic data only."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts import model_setup
from scripts import protocol_common as common
from scripts import protocol_context
from scripts import protocol_consolidate as consolidate
from tests.test_protocol_consolidate import GOOD, fake_scorer, pipeline_block, records, row

N = 6
PID = "proto-1"
FROZEN_SHA = model_setup.MANIFEST["artifact"]["sha256"]
FROZEN_DIGEST = model_setup.MANIFEST["ollama"]["model_digest"]


def model_block(**overrides):
    block = {"ollama_name": "m", "ollama_digest": FROZEN_DIGEST, "frozen_ollama_digest": FROZEN_DIGEST, "gguf_sha256": FROZEN_SHA, "frozen_gguf_sha256": FROZEN_SHA,
             "context": {"num_ctx": 4096, "num_predict": 1024, "reserved_generation_tokens": 1024}, "generation": {"seed": 0}}
    block.update(overrides)
    return block


class Fixture:
    """Three consistent runs + manifests + a registry, written the way the orchestrator writes them."""

    def __init__(self, root: Path, *, simulated=False, rows=None, protocol_id=PID, dirty=None,
                 purpose=common.PURPOSE_OFFICIAL, manifest_purpose=None, eligible=None):
        self.root, self.protocol_id = root, protocol_id
        self.registry = root / "protocol" / protocol_id / "registry.jsonl"
        self.dirs = {}
        common.registry_append(self.registry, {
            "type": "plan", "plan": {"protocol_id": protocol_id, "simulated": simulated, "purpose": purpose, "query_ids": "all",
                                      "num_ctx": 4096, "num_predict": 1024, "git_commit": "c"},
            "git": {"commit": "c", "dirty_files": dirty or []}})
        for condition in "ABC":
            experiment_id = f"{protocol_id}-{condition.lower()}"
            directory = root / f"condition_{condition.lower()}" / experiment_id
            directory.mkdir(parents=True)
            self.dirs[condition] = directory
            run_manifest = {"experiment_id": experiment_id, "condition": condition, "split": "validation",
                            "dataset_sha256": "d", "model_digest": FROZEN_DIGEST, "git_commit": "c", "retrieval_only": False,
                            "parameters": {"model_name": "m", "generation": {"seed": 0}, "prompt_version": "v3",
                                           "system_prompt_sha256": "p", "output_schema_sha256": "s",
                                           "pipeline": pipeline_block(condition)}}
            self.write(directory / "run_manifest.json", run_manifest)
            (directory / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in (rows or [row(i) for i in range(1, N + 1)])))
            self.write_context_log(directory)
            protocol_manifest = {
                "identification": {"protocol_id": protocol_id, "experiment_id": experiment_id, "condition": condition,
                                   "simulated": simulated, "status": "completed",
                                   "purpose": manifest_purpose or purpose,
                                   "official_eligible": (purpose == common.PURPOSE_OFFICIAL) if eligible is None else eligible},
                "run_manifest": {"sha256": common.sha256_file(directory / "run_manifest.json")},
                "model": model_block(), "prompt": {"version": "v3"}, "generation": {"seed": 0},
                "execution": {"queries_recorded": N, "context_checks": self.context_summary(directory)}}
            self.write(directory / "protocol_manifest.json", protocol_manifest)
            self.register(condition)

    @staticmethod
    def write_context_log(directory, *, done_reason="stop", prompt_eval=900, eval_count=120, chat_tokens=1500, n=N):
        lines = []
        for i in range(n):
            sha = f"{i:064d}"
            lines.append({"type": "request", "fits": True, "messages_sha256": sha, "chat_tokens": chat_tokens,
                          "prompt_tokens": chat_tokens + 900, "required_tokens": chat_tokens + 1924, "num_ctx": 4096})
            lines.append({"type": "response", "messages_sha256": sha, "chat_tokens": chat_tokens, "prompt_tokens": chat_tokens + 900,
                          "num_ctx": 4096, "done_reason": done_reason, "prompt_eval_count": prompt_eval, "eval_count": eval_count})
        (directory / "context_checks.jsonl").write_text("".join(json.dumps(e) + "\n" for e in lines))

    @staticmethod
    def context_summary(directory):
        return json.loads(json.dumps(protocol_context.summarize_log(directory / "context_checks.jsonl")))

    @staticmethod
    def write(path, payload):
        path.write_text(json.dumps(payload))

    def register(self, condition, **overrides):
        directory = self.dirs[condition]
        pm_path = directory / "protocol_manifest.json"
        pm = json.loads(pm_path.read_text())  # a careful forger re-stamps every reference consistently
        pm["run_manifest"]["sha256"] = common.sha256_file(directory / "run_manifest.json")
        pm["execution"]["context_checks"] = self.context_summary(directory)  # manifest and file agree unless a test says otherwise
        pm_path.write_text(json.dumps(pm))
        payload = {"type": "run", "condition": condition, "experiment_id": directory.name, "status": "completed",
                   "returncode": 0, "run_manifest_sha256": common.sha256_file(directory / "run_manifest.json"),
                   "results_sha256": common.sha256_file(directory / "results.jsonl"),
                   "protocol_manifest_sha256": common.sha256_file(directory / "protocol_manifest.json"),
                   "context_checks_sha256": common.sha256_file(directory / "context_checks.jsonl")}
        payload.update(overrides)
        common.registry_append(self.registry, payload)

    def edit(self, condition, name, change):
        path = self.dirs[condition] / name
        data = json.loads(path.read_text())
        change(data)
        path.write_text(json.dumps(data))

    def official(self, **kwargs):
        if "expected_registry_head" not in kwargs:
            kwargs["expected_registry_head"] = common.registry_head(self.registry)
        return consolidate.consolidate(self.dirs, records(N), fake_scorer, self.root / "out", mode="official",
                                       protocol_id=kwargs.pop("protocol_id", self.protocol_id), registry_path=self.registry,
                                       expected_queries=N, **kwargs)


class OfficialModeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def refused(self, fixture, pattern, **kwargs):
        with self.assertRaisesRegex(consolidate.ConsolidationError, pattern):
            fixture.official(**kwargs)
        self.assertFalse((self.root / "out").exists(), "nothing is written for a refused official consolidation")

    def test_a_consistent_authenticated_complete_protocol_is_accepted(self):
        result = Fixture(self.root).official()
        self.assertTrue(result["metrics"]["official"])
        self.assertTrue(all(c["ok"] for c in result["metrics"]["official_provenance_checks"]))
        self.assertIn("OFFICIELLE", (self.root / "out" / "report.md").read_text(encoding="utf-8"))
        self.assertNotIn("DIAGNOSTIC", (self.root / "out" / "report.md").read_text(encoding="utf-8"))

    # --- the ten refusals required by the mission
    def test_1_run_manifest_modified_after_the_run(self):
        f = Fixture(self.root)
        f.edit("B", "run_manifest.json", lambda m: m.update(note="edited"))
        self.refused(f, r"B: run_manifest.json SHA-256 equals the registry.*expected [0-9a-f]{64}, observed [0-9a-f]{64}")

    def test_2_incorrect_sha256_in_the_registry(self):
        f = Fixture(self.root)
        f.register("A", run_manifest_sha256="0" * 64)
        self.refused(f, "A: run_manifest.json SHA-256 equals the registry")

    def test_3_two_protocol_ids(self):
        f = Fixture(self.root)
        self.refused(f, "belongs to the requested protocol", protocol_id="another-protocol")

    def test_4_two_experiment_ids(self):
        f = Fixture(self.root)
        f.edit("C", "run_manifest.json", lambda m: m.update(experiment_id="proto-2-c"))
        f.register("C")  # a consistent registry entry cannot hide the wrong id
        self.refused(f, "run manifest experiment id")

    def test_5_different_model_parameters(self):
        f = Fixture(self.root)
        f.edit("B", "run_manifest.json", lambda m: m["parameters"].update(generation={"seed": 1}))
        f.register("B")
        self.refused(f, "generation")

    def test_5b_different_model_identity_or_context_in_protocol_manifests(self):
        f = Fixture(self.root)
        f.edit("B", "protocol_manifest.json", lambda m: m["model"]["context"].update(num_ctx=8192))
        f.register("B")
        self.refused(f, "identical 'model' identity")

    def test_6_different_corpus_between_b_and_c(self):
        f = Fixture(self.root)
        f.edit("C", "run_manifest.json", lambda m: m["parameters"]["pipeline"].update(corpus_sha256="other"))
        f.register("C")
        self.refused(f, "B and C: same corpus_sha256")

    def test_7_different_e5_versions(self):
        f = Fixture(self.root)
        f.edit("C", "run_manifest.json", lambda m: m["parameters"]["pipeline"]["dense"].update(revision="r2"))
        f.register("C")
        self.refused(f, "same Dense configuration")

    def test_8_different_packers(self):
        f = Fixture(self.root)
        f.edit("C", "run_manifest.json", lambda m: m["parameters"]["pipeline"]["packing"].update(max_tokens=1500))
        f.register("C")
        self.refused(f, "same packer max_tokens")

    def test_9_different_tokenizer(self):
        f = Fixture(self.root)
        f.edit("B", "run_manifest.json", lambda m: m["parameters"]["pipeline"]["packing"].update(token_counter={"counter": "other"}))
        f.register("B")
        self.refused(f, "same packer token_counter")

    def test_10_missing_manifest(self):
        f = Fixture(self.root)
        (f.dirs["A"] / "run_manifest.json").unlink()
        self.refused(f, "missing .*run_manifest.json")
        f = Fixture(Path(tempfile.mkdtemp(dir=self.root)))
        (f.dirs["B"] / "protocol_manifest.json").unlink()
        with self.assertRaisesRegex(consolidate.ConsolidationError, "protocol_manifest.json exists"):
            f.official()

    # --- provenance of the registry itself
    def test_registry_tampering_is_detected(self):
        f = Fixture(self.root)
        head = common.registry_head(f.registry)
        text = f.registry.read_text().replace('"returncode": 0', '"returncode": 0 ', 1)
        f.registry.write_text(text.replace("proto-1", "proto-X", 1))
        self.refused(f, "hash chain", expected_registry_head=head)

    def test_the_registry_head_is_mandatory_for_the_official_mode(self):
        f = Fixture(self.root)
        with self.assertRaisesRegex(consolidate.ConsolidationError, "registry head recorded outside the registry is provided"):
            consolidate.consolidate(f.dirs, records(N), fake_scorer, self.root / "out", mode="official", protocol_id=PID,
                                    registry_path=f.registry, expected_queries=N)
        self.assertFalse((self.root / "out").exists())

    def test_registry_head_pin_detects_a_rewritten_registry(self):
        f = Fixture(self.root)
        head = common.registry_head(f.registry)
        f.official(expected_registry_head=head)
        shutil_out = self.root / "out"
        for child in shutil_out.iterdir():
            child.unlink()
        shutil_out.rmdir()
        self.refused(f, "registry head", expected_registry_head="1" * 64)

    # --- completeness and run state
    def test_incomplete_condition_is_refused(self):
        f = Fixture(self.root)
        short = [row(i) for i in range(1, N)]
        (f.dirs["B"] / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in short))
        f.register("B")
        self.refused(f, "B is not exactly the 6 validation queries.*missing=\\['val-0006'\\]")

    def test_duplicate_row_is_refused(self):
        f = Fixture(self.root)
        rows = [row(i) for i in range(1, N + 1)] + [row(1)]
        (f.dirs["C"] / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        f.register("C")
        self.refused(f, "duplicated query ids")

    def test_foreign_id_is_refused(self):
        f = Fixture(self.root)
        rows = [row(i) for i in range(1, N)] + [row(99)]
        (f.dirs["A"] / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        f.register("A")
        self.refused(f, "outside the evaluation ids|not exactly")

    def test_failed_generation_is_refused_but_a_wrong_answer_is_not(self):
        f = Fixture(self.root)
        rows = [row(i) for i in range(1, N + 1)]
        rows[2] = row(3, status="provider_error", valid=False, error="adapter_provider_error")
        (f.dirs["B"] / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        f.register("B")
        self.refused(f, "B has 1 technical failure.*val-0003 generation_error")
        g = Fixture(Path(tempfile.mkdtemp(dir=self.root)))
        rows = [row(i) for i in range(1, N + 1)]
        rows[2] = row(3, dict(GOOD, destination="Oran"))  # wrong value: a measured outcome, not an error
        (g.dirs["B"] / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        g.register("B")
        self.assertTrue(g.official()["metrics"]["official"])

    def test_interrupted_run_is_refused(self):
        f = Fixture(self.root)
        f.register("A", status="interrupted", returncode=-1)
        self.refused(f, "A: last registered run completed")

    def test_simulated_run_is_refused(self):
        f = Fixture(self.root, simulated=True)
        self.refused(f, "plan is not simulated")

    def test_dirty_tree_at_start_is_refused(self):
        f = Fixture(self.root, dirty=[" M scripts/x.py"])
        self.refused(f, "committed and clean")

    def test_a_gguf_hash_different_from_the_frozen_one_is_refused(self):
        f = Fixture(self.root)
        for c in "ABC":
            f.edit(c, "protocol_manifest.json", lambda m: m["model"].update(gguf_sha256="0" * 64))
            f.register(c)
        self.refused(f, "GGUF SHA-256 recorded")

    def edit_context_log(self, f, condition, transform):
        path = f.dirs[condition] / "context_checks.jsonl"
        entries = [json.loads(line) for line in path.read_text().splitlines()]
        path.write_text("".join(json.dumps(e) + "\n" for e in transform(entries)))
        f.register(condition)  # a careful forger re-stamps the manifest summary and the registry

    def test_a_rejected_or_missing_context_check_is_refused(self):
        f = Fixture(self.root)
        self.edit_context_log(f, "C", lambda es: es + [{"type": "rejected", "fits": False, "error": "too long"}])
        self.refused(f, "C: every request passed the context check")

    def test_context_log_edited_after_the_run_is_refused_by_the_registry_hash(self):
        f = Fixture(self.root)
        path = f.dirs["B"] / "context_checks.jsonl"
        path.write_text(path.read_text().replace('"done_reason": "stop"', '"done_reason": "stop" ', 1))
        self.refused(f, "B: context_checks.jsonl SHA-256 equals the registry")

    def test_a_manifest_summary_that_differs_from_its_context_log_is_refused(self):
        f = Fixture(self.root)
        path = f.dirs["A"]
        # forge the summary, then register the hashes of the forged files WITHOUT restamping the summary
        pm = json.loads((path / "protocol_manifest.json").read_text())
        pm["execution"]["context_checks"]["responses_logged"] = 99
        (path / "protocol_manifest.json").write_text(json.dumps(pm))
        common.registry_append(f.registry, {"type": "run", "condition": "A", "experiment_id": path.name, "status": "completed",
                                            "returncode": 0, "run_manifest_sha256": common.sha256_file(path / "run_manifest.json"),
                                            "results_sha256": common.sha256_file(path / "results.jsonl"),
                                            "protocol_manifest_sha256": common.sha256_file(path / "protocol_manifest.json"),
                                            "context_checks_sha256": common.sha256_file(path / "context_checks.jsonl")})
        self.refused(f, "A: the manifest's context summary equals the one recomputed")

    def test_a_cut_response_is_refused(self):
        f = Fixture(self.root)
        def cut(entries):
            for e in entries:
                if e["type"] == "response":
                    e["done_reason"] = "length"
                    break
            return entries
        self.edit_context_log(f, "B", cut)
        self.refused(f, "B: no response was cut.*done_reason='length'")

    def test_tokens_beyond_the_window_are_refused(self):
        f = Fixture(self.root)
        def overflow(entries):
            for e in entries:
                if e["type"] == "response":
                    e["prompt_eval_count"], e["eval_count"] = 1500, 2700
                    break
            return entries
        self.edit_context_log(f, "C", overflow)
        self.refused(f, "C: no response was cut.*> num_ctx")

    def test_a_counted_prompt_that_is_not_an_upper_bound_is_refused(self):
        f = Fixture(self.root)
        def under(entries):
            for e in entries:
                if e["type"] == "response":
                    e["prompt_eval_count"] = e["chat_tokens"] + 1
                    break
            return entries
        self.edit_context_log(f, "A", under)
        self.refused(f, "A: no response was cut.*counted upper bound")

    def test_an_api_error_or_a_missing_response_is_refused(self):
        f = Fixture(self.root)
        self.edit_context_log(f, "B", lambda es: [e for e in es if e["type"] != "response"][:N] + es[-1:])
        self.refused(f, "B: Ollama answered every checked request")

    def test_missing_token_counts_alone_are_reported_but_not_blocking(self):
        f = Fixture(self.root)
        def strip(entries):
            for e in entries:
                if e["type"] == "response":
                    e.pop("prompt_eval_count"), e.pop("eval_count")
            return entries
        self.edit_context_log(f, "B", strip)
        result = f.official()
        self.assertTrue(result["metrics"]["official"])

    # --- model identity against the repository's own frozen values
    def test_a_consistent_but_wrong_model_digest_is_refused(self):
        f = Fixture(self.root)
        for c in "ABC":
            f.edit(c, "run_manifest.json", lambda m: m.update(model_digest="a" * 64))
            f.edit(c, "protocol_manifest.json", lambda m: m["model"].update(ollama_digest="a" * 64, frozen_ollama_digest="a" * 64))
            f.register(c)
        self.refused(f, "A: model digest equals the frozen digest of this repository.*frozen " + FROZEN_DIGEST)

    def test_a_simulated_digest_placeholder_is_named_as_such(self):
        f = Fixture(self.root)
        f.edit("A", "protocol_manifest.json", lambda m: m["model"].update(ollama_digest="SIMULATED-DIGEST"))
        f.register("A")
        self.refused(f, "A: model digest is not a simulated placeholder.*digest=SIMULATED-DIGEST")

    def test_a_gguf_hash_equal_to_a_forged_frozen_value_is_still_refused(self):
        f = Fixture(self.root)
        for c in "ABC":
            f.edit(c, "protocol_manifest.json", lambda m: m["model"].update(gguf_sha256="0" * 64, frozen_gguf_sha256="0" * 64))
            f.register(c)
        self.refused(f, "equal to the frozen artifact of this repository")

    def test_the_answer_cap_must_equal_the_reserve_and_the_plan(self):
        for label, change in {"cap differs from the reserve": lambda m: m["model"]["context"].update(num_predict=2048),
                              "cap absent": lambda m: m["model"]["context"].update(num_predict=None)}.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as directory:
                f = Fixture(Path(directory))
                for c in "ABC":
                    f.edit(c, "protocol_manifest.json", change)
                    f.register(c)
                with self.assertRaisesRegex(consolidate.ConsolidationError, "answer cap recorded"):
                    f.official()

    def test_an_answer_that_hit_the_cap_is_refused(self):
        f = Fixture(self.root)
        self.edit_context_log(f, "B", lambda es: [dict(e, done_reason="length", eval_count=1024) if e["type"] == "response" and e is es[1] else e for e in es])
        self.refused(f, "B: no response was cut.*done_reason='length'")

    def test_wrong_number_of_validation_queries_is_refused(self):
        f = Fixture(self.root)
        with self.assertRaisesRegex(consolidate.ConsolidationError, "6 evaluation queries, 150 expected"):
            consolidate.consolidate(f.dirs, records(N), fake_scorer, self.root / "out", mode="official",
                                    protocol_id=PID, registry_path=f.registry,
                                    expected_registry_head=common.registry_head(f.registry))  # default expected_queries = 150

    def test_the_diagnostic_mode_still_works_on_what_official_refuses(self):
        f = Fixture(self.root, simulated=True)
        short = [row(i) for i in range(1, N)]
        (f.dirs["B"] / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in short))
        result = consolidate.consolidate(f.dirs, records(N), fake_scorer, self.root / "diag", simulated=True)
        self.assertFalse(result["metrics"]["official"])
        self.assertEqual(result["metrics"]["diagnostics"]["B"]["missing_ids"], ["val-0006"])
        self.assertIn("DIAGNOSTIC", (self.root / "diag" / "report.md").read_text(encoding="utf-8"))
        self.assertIn("SIMULÉ", (self.root / "diag" / "report.md").read_text(encoding="utf-8"))


class TechnicalPreflightProtectionTests(unittest.TestCase):
    """A technical preflight is refused by the official consolidation whatever its size: the count of queries
    (here N = expected_queries, so the count is satisfied) is not what protects the official benchmark."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def refused(self, fixture, pattern):
        with self.assertRaisesRegex((consolidate.ConsolidationError, common.RegistryError), pattern):
            fixture.official()
        self.assertFalse((self.root / "out").exists())

    def test_a_complete_technical_preflight_is_refused_even_with_the_right_number_of_queries(self):
        self.refused(Fixture(self.root, purpose=common.PURPOSE_TECHNICAL_PREFLIGHT), "plan purpose is official")

    def test_a_plan_without_any_purpose_is_refused(self):
        f = Fixture(self.root)
        lines = f.registry.read_text().splitlines()
        f.registry.unlink()
        for line in lines:  # rebuild a consistent chain from a legacy plan that has no 'purpose'
            payload = json.loads(line)["payload"]
            payload.get("plan", {}).pop("purpose", None)
            common.registry_append(f.registry, payload)
        self.refused(f, "plan purpose is official")

    def test_editing_only_the_manifest_does_not_unlock_a_preflight(self):
        f = Fixture(self.root, purpose=common.PURPOSE_TECHNICAL_PREFLIGHT)
        for condition in "ABC":
            f.edit(condition, "protocol_manifest.json",
                   lambda m: m["identification"].update(purpose="official", official_eligible=True))
        self.refused(f, "plan purpose is official")  # the registry's plan, which the manifest cannot change, refuses first

    def test_a_manifest_edited_after_the_run_is_caught_by_the_registry_hash_even_when_the_plan_is_official(self):
        f = Fixture(self.root)
        f.edit("B", "protocol_manifest.json", lambda m: m["identification"].update(purpose="technical_preflight"))
        self.refused(f, "B: protocol_manifest.json SHA-256 equals the registry")

    def test_editing_the_manifest_and_re_registering_it_does_not_unlock_a_preflight(self):
        f = Fixture(self.root, purpose=common.PURPOSE_TECHNICAL_PREFLIGHT)
        for condition in "ABC":
            f.edit(condition, "protocol_manifest.json",
                   lambda m: m["identification"].update(purpose="official", official_eligible=True))
            f.register(condition)  # the registry is consistent again, but its plan still says technical_preflight
        self.refused(f, "plan purpose is official")

    def test_editing_the_plan_inside_the_registry_breaks_the_hash_chain(self):
        f = Fixture(self.root, purpose=common.PURPOSE_TECHNICAL_PREFLIGHT)
        head = common.registry_head(f.registry)
        f.registry.write_text(f.registry.read_text().replace('"purpose": "technical_preflight"', '"purpose": "official"', 1))
        with self.assertRaises((consolidate.ConsolidationError, common.RegistryError)):
            f.official(expected_registry_head=head)

    def test_an_official_plan_does_not_cover_a_manifest_that_says_preflight_or_not_eligible(self):
        for kwargs, label in (({"manifest_purpose": common.PURPOSE_TECHNICAL_PREFLIGHT}, "preflight purpose"),
                              ({"eligible": False}, "not eligible")):
            with self.subTest(label), tempfile.TemporaryDirectory() as d:
                f = Fixture(Path(d), **kwargs)
                with self.assertRaisesRegex(consolidate.ConsolidationError, "purpose is official and the run is official-eligible"):
                    f.official()


class RegistryTests(unittest.TestCase):
    def test_chain_append_read_and_break(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            first = common.registry_append(path, {"a": 1})
            second = common.registry_append(path, {"b": 2})
            self.assertEqual(second["prev_sha256"], first["entry_sha256"])
            self.assertEqual(len(common.registry_read(path)), 2)
            lines = path.read_text().splitlines()
            path.write_text("\n".join(reversed(lines)) + "\n")
            with self.assertRaises(common.RegistryError):
                common.registry_read(path)
            with self.assertRaises(common.RegistryError):
                common.registry_read(Path(d) / "missing.jsonl")


if __name__ == "__main__":
    unittest.main()
