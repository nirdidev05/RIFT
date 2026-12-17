import copy
import hashlib
import io
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

from scripts import model_setup as setup


class ModelSetupTests(unittest.TestCase):
    def setUp(self):
        self.artifact = b"fixture-gguf"
        self.expected = {
            "bytes": len(self.artifact),
            "sha256": hashlib.sha256(self.artifact).hexdigest(),
        }

    def test_missing_and_invalid_artifact_host_urls_are_rejected(self):
        for value in (None, "", "http://host/model.gguf", "model.gguf", "https://user:pass@host/model.gguf"):
            with self.subTest(value=value), self.assertRaises(setup.SetupError):
                setup.validate_url(value, https_only=True)

    def test_invalid_ollama_host_url_is_rejected(self):
        for host in ("not-a-url", "http://localhost:11434/api"):
            with self.subTest(host=host), patch.dict(os.environ, {"OLLAMA_BASE_URL": host}):
                with self.assertRaises(setup.SetupError):
                    setup.ollama_base_url()

    def test_cli_and_server_versions_must_match_manifest(self):
        completed = SimpleNamespace(returncode=0, stdout="ollama version is 0.40.16", stderr="")
        with patch("scripts.model_setup.shutil.which", return_value="ollama"), patch("scripts.model_setup.subprocess.run", return_value=completed), patch("scripts.model_setup.api", return_value={"version": "0.40.16"}):
            self.assertEqual(setup.check_runtime(), "ollama")
        with patch("scripts.model_setup.shutil.which", return_value="ollama"), patch("scripts.model_setup.subprocess.run", return_value=completed), patch("scripts.model_setup.api", return_value={"version": "0.40.17"}):
            with self.assertRaisesRegex(setup.SetupError, "server 0.40.16"):
                setup.check_runtime()

    def test_download_verifies_checksum_and_skips_valid_local_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model_dir = root / "models"
            model_path = model_dir / "model.gguf"
            manifest = copy.deepcopy(setup.MANIFEST)
            manifest["artifact"] = self.expected
            with patch.object(setup, "MODEL_DIR", model_dir), patch.object(setup, "MODEL_PATH", model_path), patch.object(setup, "MANIFEST", manifest), patch("scripts.model_setup.urllib.request.urlopen", return_value=io.BytesIO(self.artifact)) as get:
                result = setup.download("https://artifact.invalid/model.gguf")
                self.assertEqual(result.read_bytes(), self.artifact)
                self.assertEqual(setup.sha256_file(result), self.expected["sha256"])
                get.assert_called_once()
                self.assertEqual(setup.download("https://unused.invalid/model.gguf"), model_path)
                get.assert_called_once()

    def test_download_rejects_bad_checksum_before_promoting_file(self):
        with tempfile.TemporaryDirectory() as directory:
            model_dir = Path(directory) / "models"
            model_path = model_dir / "model.gguf"
            manifest = copy.deepcopy(setup.MANIFEST)
            manifest["artifact"] = {"bytes": len(self.artifact), "sha256": "0" * 64}
            with patch.object(setup, "MODEL_DIR", model_dir), patch.object(setup, "MODEL_PATH", model_path), patch.object(setup, "MANIFEST", manifest), patch("scripts.model_setup.urllib.request.urlopen", return_value=io.BytesIO(self.artifact)):
                with self.assertRaisesRegex(setup.SetupError, "SHA-256 mismatch"):
                    setup.download("https://artifact.invalid/model.gguf")
            self.assertFalse(model_path.exists())
            self.assertFalse((model_dir / "model.gguf.part").exists())

    def test_dotenv_is_loaded_without_overriding_exported_values(self):
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory) / ".env"
            env_file.write_text("OLLAMA_BASE_URL=http://127.0.0.1:1234\nOLLAMA_SEED=0\n", encoding="utf-8")
            with patch.dict(os.environ, {"OLLAMA_BASE_URL": "http://localhost:9999"}, clear=True):
                setup.load_dotenv(env_file)
                self.assertEqual(os.environ["OLLAMA_BASE_URL"], "http://localhost:9999")
                self.assertEqual(os.environ["OLLAMA_SEED"], "0")

    def test_modelfile_uses_relative_path_and_pinned_generation_defaults(self):
        template = "TEMPLATE {{ .Prompt }}"
        details = {
            "template": template,
            "system": "system prompt",
            "parameters": "repeat_penalty 1.05\ntop_k 20\ntop_p 0.8",
        }
        manifest = copy.deepcopy(setup.MANIFEST)
        manifest["ollama"]["template_sha256"] = hashlib.sha256(template.encode()).hexdigest()
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            with patch.object(setup, "MANIFEST", manifest):
                one = setup._write_modelfile(details, Path(first), "model.gguf").read_text()
                two = setup._write_modelfile(details, Path(second), "model.gguf").read_text()
        self.assertEqual(one, two)
        text = one
        self.assertIn("FROM ./model.gguf", text)
        self.assertNotIn("/machine-one", text)
        for setting in ("repeat_penalty 1.05", "top_k 20", "top_p 0.8"):
            self.assertIn("PARAMETER " + setting, text)

    def test_modelfile_refuses_wrong_base_model_digest(self):
        with patch("scripts.model_setup.check_runtime"), patch("scripts.model_setup.named_model", return_value={"digest": "wrong"}):
            with self.assertRaisesRegex(setup.SetupError, "Template model digest mismatch"):
                setup.make_modelfile()

    def test_registration_refuses_wrong_model_digest(self):
        with patch("scripts.model_setup.check_runtime"), patch("scripts.model_setup.make_modelfile"), patch("scripts.model_setup.shutil.which", return_value="ollama"), patch("scripts.model_setup.subprocess.run"), patch("scripts.model_setup.named_model", return_value={"name": setup.MANIFEST["ollama_name"], "digest": "wrong"}):
            with self.assertRaisesRegex(setup.SetupError, "Registered model digest mismatch"):
                setup.register()

    def test_generation_options_match_manifest_and_enforce_seed(self):
        expected = setup.MANIFEST["ollama"]["generation"]
        with patch.dict(os.environ, {"OLLAMA_SEED": str(expected["seed"])}):
            options = setup.generation_options()
        self.assertEqual(options, {key: expected[key] for key in ("temperature", "seed", "repeat_penalty", "top_k", "top_p")})
        with patch.dict(os.environ, {"OLLAMA_SEED": "77"}):
            with self.assertRaisesRegex(setup.SetupError, "pinned seed"):
                setup.generation_options()

    def test_smoke_sends_all_pinned_parameters_and_checks_served_model(self):
        name = setup.MANIFEST["ollama_name"]
        digest = setup.MANIFEST["ollama"]["model_digest"]
        response = {"model": name + ":latest", "message": {"content": "{\"ok\":true}"}}
        with patch("scripts.model_setup.check_runtime"), patch("scripts.model_setup.configured_model", return_value=name), patch("scripts.model_setup.verify_registered_model", return_value={"digest": digest}), patch("scripts.model_setup.api", return_value=response) as api:
            setup.smoke()
        payload = api.call_args.args[1]
        generation = setup.MANIFEST["ollama"]["generation"]
        self.assertEqual(payload["options"], {key: generation[key] for key in ("temperature", "seed", "repeat_penalty", "top_k", "top_p")})
        self.assertFalse(payload["stream"])
        self.assertEqual(payload["model"], name)

    def test_smoke_refuses_wrong_served_model_and_missing_model(self):
        name = setup.MANIFEST["ollama_name"]
        with patch("scripts.model_setup.check_runtime"), patch("scripts.model_setup.configured_model", return_value=name), patch("scripts.model_setup.verify_registered_model", return_value={}), patch("scripts.model_setup.api", return_value={"model": "other", "message": {"content": "{\"ok\":true}"}}):
            with self.assertRaisesRegex(setup.SetupError, "Wrong model served"):
                setup.smoke()
        with patch("scripts.model_setup.check_runtime"), patch("scripts.model_setup.configured_model", return_value=name), patch("scripts.model_setup.named_model", return_value=None):
            with self.assertRaisesRegex(setup.SetupError, "no fallback"):
                setup.verify_registered_model()


if __name__ == "__main__":
    unittest.main()
