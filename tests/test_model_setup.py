import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts.model_setup import SetupError, smoke, verify_file


class ArtifactVerificationTests(unittest.TestCase):
    def test_exact_hash_and_size_pass(self):
        data = b"fixture"
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "fixture.gguf"
            p.write_bytes(data)
            verify_file(p, {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})

    def test_bad_hash_fails(self):
        data = b"fixture"
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "fixture.gguf"
            p.write_bytes(data)
            with self.assertRaisesRegex(SetupError, "SHA-256 mismatch"):
                verify_file(p, {"bytes": len(data), "sha256": "0" * 64})

    def test_bad_size_fails(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "fixture.gguf"
            p.write_bytes(b"fixture")
            with self.assertRaisesRegex(SetupError, "size mismatch"):
                verify_file(p, {"bytes": 8, "sha256": hashlib.sha256(b"fixture").hexdigest()})

    def test_smoke_refuses_missing_registered_model(self):
        with patch("scripts.model_setup.check_runtime"), patch("scripts.model_setup.named_model", return_value=None):
            with self.assertRaisesRegex(SetupError, "no fallback"):
                smoke()

    def test_missing_model_fails(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(SetupError, "missing"):
                verify_file(Path(d) / "absent.gguf")


if __name__ == "__main__":
    unittest.main()
