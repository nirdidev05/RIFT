"""Offline tests of the GGUF token counter wrapper, using a fake ``llama-tokenize`` script."""

from __future__ import annotations

import hashlib
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import gguf_token_counter as counter_module
from scripts.gguf_token_counter import GGUFTokenCounter, GGUFTokenizerError

FAKE_GGUF = b"fake-gguf-bytes"


def write_fake_binary(directory: Path, body: str) -> Path:
    path = directory / "llama-tokenize"
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


GOOD_BODY = """\
if [ "$1" = "--version" ]; then echo "version: test (build 12177, commit 6c01da627)" >&2; exit 0; fi
cat > /dev/null
echo "[11,22,33]"
echo "Total number of tokens: 3"
"""


class CounterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.gguf = self.directory / "model.gguf"
        self.gguf.write_bytes(FAKE_GGUF)

    def build(self, body: str = GOOD_BODY) -> GGUFTokenCounter:
        binary = write_fake_binary(self.directory, body)
        with patch.multiple(
            counter_module,
            GGUF_BYTES=len(FAKE_GGUF),
            GGUF_SHA256=hashlib.sha256(FAKE_GGUF).hexdigest(),
            TOKENIZER_BINARY_SHA256=hashlib.sha256(binary.read_bytes()).hexdigest(),
        ):
            return GGUFTokenCounter(self.gguf, binary)

    def test_counts_and_caches_by_exact_string(self):
        counter = self.build()
        self.assertEqual(counter.count_tokens("abc"), 3)
        self.assertEqual(counter.count_tokens("abc"), 3)
        self.assertEqual(counter.calls, 1)  # identical text: cached
        counter.count_tokens("abc\n")
        self.assertEqual(counter.calls, 2)  # a different string is counted again

    def test_identity_is_reported_for_traces(self):
        identity = self.build().identity()
        self.assertEqual(identity["gguf_sha256"], counter_module.GGUF_SHA256)
        self.assertFalse(identity["add_special"])
        self.assertFalse(identity["parse_special"])
        self.assertIn("--no-bos", identity["flags"])
        self.assertIn("--no-parse-special", identity["flags"])

    def test_missing_files_fail_explicitly(self):
        with self.assertRaisesRegex(GGUFTokenizerError, "llama-tokenize not found"):
            GGUFTokenCounter(self.gguf, self.directory / "absent")
        binary = write_fake_binary(self.directory, GOOD_BODY)
        with self.assertRaisesRegex(GGUFTokenizerError, "GGUF not found"):
            GGUFTokenCounter(self.directory / "absent.gguf", binary)

    def test_gguf_or_binary_that_differ_from_the_pinned_identity_are_refused(self):
        binary = write_fake_binary(self.directory, GOOD_BODY)
        with self.assertRaisesRegex(GGUFTokenizerError, "differs from the pinned"):
            GGUFTokenCounter(self.gguf, binary)  # real pinned hashes do not match the fake
        with patch.multiple(
            counter_module,
            GGUF_BYTES=len(FAKE_GGUF),
            GGUF_SHA256="0" * 64,
            TOKENIZER_BINARY_SHA256=hashlib.sha256(binary.read_bytes()).hexdigest(),
        ):
            with self.assertRaisesRegex(GGUFTokenizerError, "GGUF SHA-256"):
                GGUFTokenCounter(self.gguf, binary)
        with patch.multiple(
            counter_module,
            GGUF_BYTES=1,
            GGUF_SHA256=hashlib.sha256(FAKE_GGUF).hexdigest(),
            TOKENIZER_BINARY_SHA256=hashlib.sha256(binary.read_bytes()).hexdigest(),
        ):
            with self.assertRaisesRegex(GGUFTokenizerError, "GGUF size"):
                GGUFTokenCounter(self.gguf, binary)

    def test_wrong_llama_cpp_build_is_refused(self):
        body = GOOD_BODY.replace("build 12177, commit 6c01da627", "build 1, commit abc")
        binary = write_fake_binary(self.directory, body)
        with patch.multiple(
            counter_module,
            GGUF_BYTES=len(FAKE_GGUF),
            GGUF_SHA256=hashlib.sha256(FAKE_GGUF).hexdigest(),
            TOKENIZER_BINARY_SHA256=hashlib.sha256(binary.read_bytes()).hexdigest(),
        ):
            with self.assertRaisesRegex(GGUFTokenizerError, "llama.cpp build"):
                GGUFTokenCounter(self.gguf, binary)

    def test_tokenizer_failures_and_garbage_are_errors_not_fallbacks(self):
        cases = {
            "non-zero exit": 'if [ "$1" = "--version" ]; then echo "build 12177, commit 6c01da627" >&2; exit 0; fi\necho boom >&2\nexit 3\n',
            "unexpected output": 'if [ "$1" = "--version" ]; then echo "build 12177, commit 6c01da627" >&2; exit 0; fi\ncat >/dev/null\necho "hello"\n',
            "count disagrees": 'if [ "$1" = "--version" ]; then echo "build 12177, commit 6c01da627" >&2; exit 0; fi\ncat >/dev/null\necho "[1,2]"\necho "Total number of tokens: 3"\n',
        }
        for label, body in cases.items():
            with self.subTest(label=label):
                counter = self.build(body)
                with self.assertRaises(GGUFTokenizerError):
                    counter.count_tokens("text")

    def test_non_string_is_rejected(self):
        with self.assertRaises(TypeError):
            self.build().count_tokens(None)  # type: ignore[arg-type]

    def test_default_paths_come_from_the_environment(self):
        binary = write_fake_binary(self.directory, GOOD_BODY)
        env = {counter_module.ENV_GGUF_PATH: str(self.gguf), counter_module.ENV_TOKENIZER_BINARY: str(binary)}
        with patch.dict(os.environ, env), patch.multiple(
            counter_module,
            GGUF_BYTES=len(FAKE_GGUF),
            GGUF_SHA256=hashlib.sha256(FAKE_GGUF).hexdigest(),
            TOKENIZER_BINARY_SHA256=hashlib.sha256(binary.read_bytes()).hexdigest(),
        ):
            self.assertEqual(GGUFTokenCounter().count_tokens("x"), 3)


if __name__ == "__main__":
    unittest.main()
