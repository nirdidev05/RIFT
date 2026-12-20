"""Non-regression of the protected A/B/C benchmark when condition D is present.

* The A/B/C scripts, tests, model files, corpus and PROTOCOL.md are byte-identical (LF-normalised) to the
  reference taken at HEAD b66b120, before condition D existed (``tests/data/protected_abc_sha256.json``).
* A, B, C and the protocol never import condition D or its Guard.
* The protocol still knows exactly three conditions: adding D to the A/B/C protocol (runner, consolidation,
  Holm family) is a protocol change that needs explicit validation and is NOT part of this integration.
"""

from __future__ import annotations

import ast
import hashlib
import json
import unittest
from pathlib import Path

from scripts import preflight_condition_d, protocol_common

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = json.loads((ROOT / "tests" / "data" / "protected_abc_sha256.json").read_text(encoding="utf-8"))
ABC_MODULES = (
    "condition_a_pipeline", "run_condition_a_validation", "dense_retrieval", "run_condition_b_validation",
    "condition_c_pipeline", "run_condition_c_validation", "bm25_retriever", "rrf_fusion", "demo_packer",
    "dense_retriever", "dense_compat", "experiment_adapter", "gguf_token_counter", "model_setup",
    "protocol_common", "protocol_consolidate", "protocol_context", "protocol_stats", "run_protocol",
)


def lf_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


class ProtectedFilesTests(unittest.TestCase):
    def test_every_protected_file_is_unchanged(self):
        changed = [p for p, h in MANIFEST["files"].items() if not (ROOT / p).is_file() or lf_sha256(ROOT / p) != h]
        self.assertEqual(changed, [], f"protected A/B/C files changed or missing: {changed}")

    def test_the_manifest_covers_the_protected_components(self):
        files = MANIFEST["files"]
        for required in ("scripts/dense_retrieval.py", "scripts/condition_c_pipeline.py", "scripts/condition_a_pipeline.py",
                         "scripts/demo_packer.py", "scripts/experiment_adapter.py", "scripts/gguf_token_counter.py",
                         "scripts/bm25_retriever.py", "scripts/rrf_fusion.py", "scripts/protocol_stats.py",
                         "scripts/protocol_consolidate.py", "scripts/run_protocol.py", "model/model_manifest.json",
                         "corpus/data/annotated_examples_v0.2.1.jsonl", "PROTOCOL.md"):
            self.assertIn(required, files)
        self.assertGreaterEqual(len(files), 40)


class IndependenceTests(unittest.TestCase):
    def test_abc_and_the_protocol_do_not_depend_on_d(self):
        for name in ABC_MODULES:
            tree = ast.parse((ROOT / "scripts" / f"{name}.py").read_text(encoding="utf-8"))
            imported = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imported |= {a.name for a in node.names}
                elif isinstance(node, ast.ImportFrom):
                    imported.add(node.module or "")
                    imported |= {a.name for a in node.names}
            self.assertFalse({i for i in imported if "rift_d" in i or "condition_d" in i}, f"{name} imports D")

    def test_the_protocol_still_has_exactly_the_three_abc_conditions(self):
        self.assertEqual(protocol_common.CONDITIONS, ("A", "B", "C"))

    def test_the_adapter_accepted_d_before_and_still_accepts_the_other_conditions(self):
        from scripts import experiment_adapter

        self.assertEqual(set(experiment_adapter.CONDITIONS), {"A", "B", "C", "D"})


class PreflightTests(unittest.TestCase):
    def test_the_d_specific_preflight_checks_pass_without_any_inference(self):
        failed = [c for c in preflight_condition_d.d_checks() if not c["ok"]]
        self.assertEqual(failed, [])


if __name__ == "__main__":
    unittest.main()
