"""Hardening of the orchestration: clean-tree rule, manifests before/after the run, child guards, model identity."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import model_setup
from scripts import protocol_common as common
from scripts import protocol_context as ctx
from scripts import run_protocol as protocol

IDS = [f"val-{i:04d}" for i in range(1, 4)]
_CHILD_OUT = tempfile.TemporaryDirectory()  # removed at interpreter exit
FROZEN = model_setup.MANIFEST["artifact"]["sha256"]


class CharCounter:
    def count_tokens(self, text):
        return len(text)


class DirtyTreeTests(unittest.TestCase):
    STATUS = " M scripts/a.py\n?? scripts/new.py\n?? .DS_Store\n?? references/.DS_Store\n?? runs/condition_a/x/results.jsonl\n M runs/old/result.json\n"

    def test_only_code_changes_count_and_noise_and_run_outputs_do_not(self):
        with patch.object(common, "_command", return_value=self.STATUS):
            self.assertEqual(common.dirty_files(), [" M scripts/a.py", "?? scripts/new.py", " M runs/old/result.json"])
        with patch.object(common, "_command", return_value="?? .DS_Store\n"):
            self.assertEqual(common.dirty_files(), [])
        with patch.object(common, "_command", return_value=None):
            self.assertEqual(common.dirty_files(), ["<git status unavailable>"])

    def test_official_run_refuses_a_dirty_tree_and_lists_the_files_without_touching_anything(self):
        error = io.StringIO()
        with (
            patch.object(common, "dirty_files", return_value=[" M scripts/a.py", "?? scripts/new.py"]),
            patch.object(protocol, "orchestrate") as orchestrate,
            contextlib.redirect_stderr(error),
        ):
            code = protocol.main(["run", "--protocol-id", "x", "--source-root", "/x", "--confirm-official-run"])
        self.assertEqual(code, 2)
        orchestrate.assert_not_called()
        self.assertIn("not clean", error.getvalue())
        self.assertIn("M scripts/a.py", error.getvalue())
        self.assertIn("?? scripts/new.py", error.getvalue())

    def test_orchestrate_itself_refuses_when_a_clean_tree_is_required(self):
        with tempfile.TemporaryDirectory() as d, patch.object(common, "dirty_files", return_value=["?? x.py"]):
            called = []
            with self.assertRaisesRegex(protocol.ProtocolError, "(?s)not clean.*x.py"):
                protocol.orchestrate(protocol_id="p", source_root=Path("/s"), runs_root=Path(d), query_ids=None,
                                     expected_ids=IDS, require_clean=True,
                                     mains={c: (lambda argv: called.append(argv) or 0) for c in "ABC"}, log=lambda *_: None)
            self.assertEqual(called, [])

    def test_a_simulated_preflight_may_run_dirty_but_the_manifest_says_it_is_not_official(self):
        manifest = common.build_start_manifest(condition="A", run_id="p-a", protocol_id="p", simulated=True,
                                               expected_queries=3, validation_file=None, validation_sha256=None,
                                               gguf_path=None, gguf_sha256=None, git={"commit": "c"})
        self.assertFalse(manifest["identification"]["official_eligible"])
        self.assertTrue(manifest["identification"]["simulated"])
        with patch.object(common, "dirty_files", return_value=[]):
            clean = common.build_start_manifest(condition="A", run_id="p-a", protocol_id="p", simulated=False,
                                                expected_queries=3, validation_file=None, validation_sha256=None,
                                                gguf_path=None, gguf_sha256=None, git={"commit": "c"},
                                                purpose=common.PURPOSE_OFFICIAL)
            default = common.build_start_manifest(condition="A", run_id="p-a", protocol_id="p", simulated=False,
                                                  expected_queries=3, validation_file=None, validation_sha256=None,
                                                  gguf_path=None, gguf_sha256=None, git={"commit": "c"})
        self.assertTrue(clean["identification"]["official_eligible"])
        self.assertEqual(clean["identification"]["purpose"], "official")
        # fail-closed: without an explicit official purpose, even a real run on a clean tree is a technical preflight
        self.assertFalse(default["identification"]["official_eligible"])
        self.assertEqual(default["identification"]["purpose"], "technical_preflight")
        with self.assertRaises(ValueError):
            common.build_start_manifest(condition="A", run_id="p-a", protocol_id="p", simulated=False, expected_queries=3,
                                        validation_file=None, validation_sha256=None, gguf_path=None, gguf_sha256=None,
                                        git={"commit": "c"}, purpose="official-ish")


class ManifestLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.seen_at_start: dict = {}

    def mains(self, *, interrupt_on=None, rows=IDS):
        def make(condition):
            def main(argv):
                directory = Path(argv[argv.index("--output-dir") + 1])
                start = json.loads((directory / "protocol_manifest.json").read_text())
                self.seen_at_start[condition] = (start["identification"]["status"], start["model"]["gguf_sha256"])
                if condition == interrupt_on:
                    raise KeyboardInterrupt
                (directory / "run_manifest.json").write_text(json.dumps(
                    {"model_digest": "md", "dataset_sha256": "d", "parameters": {"generation": {"seed": 0}, "pipeline": {}}}))
                (directory / "results.jsonl").write_text("".join(json.dumps({"id": i, "adapter_status": "ok", "schema_valid": True,
                                                                           "error": None, "latency_ms": {"total": 5.0}}) + "\n" for i in rows))
                (directory / "context_checks.jsonl").write_text(json.dumps({"fits": True, "required_tokens": 100, "prompt_tokens": 80}) + "\n" * 1)
                return 0
            return main
        return {c: make(c) for c in "ABC"}

    def orchestrate(self, **kwargs):
        values = dict(protocol_id="p", source_root=Path("/s"), runs_root=self.root, query_ids=None, expected_ids=IDS,
                      gguf_sha256=FROZEN, mains=self.mains(), log=lambda *_: None)
        values.update(kwargs)
        return protocol.orchestrate(**values)

    def test_manifest_exists_before_the_run_and_is_completed_after(self):
        record = self.orchestrate()
        self.assertEqual(set(self.seen_at_start.values()), {("running", FROZEN)})  # same status and GGUF SHA for A, B, C
        for condition in "ABC":
            manifest = json.loads((protocol.run_directory(self.root, condition, "p") / "protocol_manifest.json").read_text())
            self.assertEqual(manifest["identification"]["status"], "completed")
            self.assertEqual(manifest["execution"]["successes"], 3)
            self.assertEqual(manifest["execution"]["context_checks"]["checked_requests"], 1)
            self.assertTrue(manifest["run_manifest"]["sha256"] and manifest["execution"]["results_sha256"])
            self.assertEqual(manifest["model"]["ollama_digest"], "md")
            self.assertTrue(manifest["identification"]["finished_utc"])
        self.assertEqual(len(common.registry_read(self.root / "protocol" / "p" / protocol.REGISTRY)), 4)  # plan + 3 runs
        self.assertEqual(record["registry_head"], common.registry_head(self.root / "protocol" / "p" / protocol.REGISTRY))

    def test_an_interruption_keeps_the_initial_information_and_is_registered(self):
        order = protocol.condition_order("p", protocol.DEFAULT_SEED)
        with self.assertRaises(KeyboardInterrupt):
            self.orchestrate(mains=self.mains(interrupt_on=order[1]))
        manifest = json.loads((protocol.run_directory(self.root, order[1], "p") / "protocol_manifest.json").read_text())
        self.assertEqual(manifest["identification"]["status"], "interrupted")
        self.assertEqual(manifest["model"]["gguf_sha256"], FROZEN)          # initial information survives
        self.assertTrue(manifest["git"]["commit"] and manifest["identification"]["created_utc"])
        last = common.registry_read(self.root / "protocol" / "p" / protocol.REGISTRY)[-1]["payload"]
        self.assertEqual((last["condition"], last["status"], last["returncode"]), (order[1], "interrupted", -1))

    def test_an_incomplete_run_is_registered_as_failed_not_completed(self):
        with self.assertRaisesRegex(protocol.ProtocolError, "did not complete.*2/3 rows"):
            self.orchestrate(mains=self.mains(rows=IDS[:2]))
        first = protocol.condition_order("p", protocol.DEFAULT_SEED)[0]
        manifest = json.loads((protocol.run_directory(self.root, first, "p") / "protocol_manifest.json").read_text())
        self.assertEqual((manifest["identification"]["status"], manifest["execution"]["interrupted"]), ("failed", 1))
        last = common.registry_read(self.root / "protocol" / "p" / protocol.REGISTRY)[-1]["payload"]
        self.assertEqual(last["status"], "failed")

    def test_resume_is_refused_after_the_code_changed(self):
        order = protocol.condition_order("p", protocol.DEFAULT_SEED)
        with self.assertRaises(KeyboardInterrupt):
            self.orchestrate(mains=self.mains(interrupt_on=order[1]))
        real = common.git_info()
        with patch.object(common, "git_info", return_value={**real, "commit": "0" * 40}):
            with self.assertRaisesRegex(protocol.ProtocolError, r"plan differs on \['git_commit'\]"):
                self.orchestrate(resume=True)

    def test_a_tampered_registry_blocks_the_resume(self):
        order = protocol.condition_order("p", protocol.DEFAULT_SEED)
        with self.assertRaises(KeyboardInterrupt):
            self.orchestrate(mains=self.mains(interrupt_on=order[1]))
        registry = self.root / "protocol" / "p" / protocol.REGISTRY
        registry.write_text(registry.read_text().replace('"protocol_id": "p"', '"protocol_id": "q"', 1))
        with self.assertRaisesRegex(protocol.ProtocolError, "hash chain|modified"):
            self.orchestrate(resume=True)


class ModelIdentityTests(unittest.TestCase):
    def test_a_b_and_c_manifests_carry_exactly_the_same_model_identity(self):
        manifests = {c: common.build_start_manifest(
            condition=c, run_id=f"p-{c.lower()}", protocol_id="p", simulated=False, expected_queries=150,
            validation_file=None, validation_sha256="d" * 64, gguf_path=None, gguf_sha256=FROZEN, git={"commit": "c"})
            for c in "ABC"}
        models = {c: json.dumps(m["model"], sort_keys=True) for c, m in manifests.items()}
        self.assertEqual(len(set(models.values())), 1)
        identity = manifests["A"]["model"]
        self.assertEqual(identity["gguf_sha256"], FROZEN)
        self.assertEqual(identity["context"]["num_ctx"], ctx.NUM_CTX)
        self.assertEqual(identity["context"]["num_predict"], ctx.NUM_PREDICT)
        for key in ("ollama_name", "frozen_ollama_digest", "ollama_version_expected", "gguf_bytes", "generation"):
            self.assertIn(key, identity)
        self.assertEqual(identity["generation"], model_setup.MANIFEST["ollama"]["generation"])
        for key in ("prompt", "generation", "data"):
            self.assertEqual(len({json.dumps(m[key], sort_keys=True) for m in manifests.values()}), 1, key)


class ChildProtectionTests(unittest.TestCase):
    def run_child(self, argv, main, *, counter_factory=lambda *a: CharCounter()):
        error = io.StringIO()
        with contextlib.redirect_stderr(error):
            code = protocol.run_child("B", argv, simulated=False, gguf_path=None, tokenizer_binary=None,
                                      main=main, counter_factory=counter_factory)
        return code, error.getvalue()

    BASE = ["--split", "validation", "--source-root", "/s", "--output-dir", _CHILD_OUT.name]

    def test_only_the_validation_split_reaches_a_runner(self):
        called = []
        for argv in (["--split", "test", "--source-root", "/s", "--output-dir", "/o"],
                     self.BASE + ["--confirm-final-test"],
                     ["--source-root", "/s", "--output-dir", "/o"]):
            code, error = self.run_child(argv, lambda a: called.append(a) or 0)
            self.assertEqual(code, 2, argv)
            self.assertIn("validation split", error)
        self.assertEqual(called, [])

    def test_the_orchestrator_never_builds_a_test_command(self):
        calls = []
        with tempfile.TemporaryDirectory() as d:
            def main(argv):
                calls.append(argv)
                out = Path(argv[argv.index("--output-dir") + 1])
                out.mkdir(parents=True, exist_ok=True)
                (out / "results.jsonl").write_text("".join(json.dumps({"id": i}) + "\n" for i in IDS))
                return 0

            protocol.orchestrate(protocol_id="p", source_root=Path("/s"), runs_root=Path(d), query_ids=None, expected_ids=IDS,
                                 mains={c: main for c in "ABC"}, log=lambda *_: None)
        for argv in calls:
            self.assertEqual(argv[argv.index("--split") + 1], "validation")
            self.assertNotIn("--confirm-final-test", argv)
            self.assertFalse(any("test" in a.lower() and a.endswith(".jsonl") for a in argv))

    def test_the_child_installs_the_test_split_guard_before_the_runner_starts(self):
        with tempfile.TemporaryDirectory() as d:
            staged = Path(d) / "staging.txt"
            staged.write_text("{}")
            target = staged.rename(Path(d) / "eval_test.jsonl")

            def main(argv):
                open(target)  # must raise: the guard is inherited by the child
                return 0

            with self.assertRaises(common.TestSplitAccessError):
                self.run_child(self.BASE, main)

    def test_the_child_installs_the_context_guard_so_an_oversized_prompt_never_leaves_the_process(self):
        sent = []

        def main(argv):
            with self.assertRaises(ctx.ContextBudgetError):
                model_setup.api("/api/chat", {"messages": [{"role": "system", "content": "x" * 20000},
                                                           {"role": "user", "content": "y"}], "options": {}})
            return 0

        with patch.object(model_setup.urllib.request, "urlopen", side_effect=lambda *a, **k: sent.append(a)):
            code, _ = self.run_child(self.BASE, main)
        self.assertEqual((code, sent), (0, []))
        log = Path(_CHILD_OUT.name) / "context_checks.jsonl"
        if log.exists():  # the guard logged the rejection (the directory is created on demand)
            self.assertFalse(json.loads(log.read_text().splitlines()[-1])["fits"])

    def test_a_missing_or_broken_tokenizer_stops_the_child_without_fallback(self):
        called = []

        def broken(*_):
            raise RuntimeError("llama-tokenize not found")

        code, error = self.run_child(self.BASE, lambda a: called.append(a) or 0, counter_factory=broken)
        self.assertEqual((code, called), (2, []))
        self.assertIn("token counter is required", error)
        self.assertIn("llama-tokenize not found", error)


if __name__ == "__main__":
    unittest.main()
