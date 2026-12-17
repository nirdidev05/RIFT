"""Actual local Ollama integration check; never mocks Ollama."""
import os
import unittest

from scripts.model_setup import MODEL_PATH, smoke, verify_file


@unittest.skipUnless(os.environ.get("RIFT_RUN_OLLAMA_INTEGRATION") == "1",
                     "set RIFT_RUN_OLLAMA_INTEGRATION=1 on a prepared local model")
class OllamaLiveIntegrationTests(unittest.TestCase):
    def test_exact_gguf_and_live_inference(self):
        verify_file(MODEL_PATH)
        smoke()


if __name__ == "__main__":
    unittest.main()
