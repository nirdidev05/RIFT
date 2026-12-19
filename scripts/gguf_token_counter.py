"""Authoritative demonstration token counter: the vocabulary embedded in the frozen GGUF.

Reconstructed from the method validated in phases 2.3.6 and 2.3.6.1. The count comes from the pinned
llama.cpp ``llama-tokenize`` (build 12177, the revision used by Ollama 0.40.16) opened on the exact
frozen GGUF in vocabulary-only mode (``llama_model_params.vocab_only = true``; no weights are loaded,
no inference is run). Flags: ``--stdin --no-bos --no-parse-special --ids --show-count``, which means
``add_special=False`` and ``parse_special=False``: no BOS/EOS is inserted and special-token spellings
are ordinary text. The whole concatenated string is counted in a single call, never summed per demo.

There is no fallback: a missing binary, a binary or GGUF that differs from the pinned identity, a
tokenizer error or an unparsable answer all raise :class:`GGUFTokenizerError`. The E5 tokenizer, a
Hugging Face Qwen tokenizer, character counts and word counts are never substituted.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
GGUF_SHA256 = "1731fe442315dbca7113323d66118961a28473dbfa3503060ea74d118a8d0805"
GGUF_BYTES = 4_683_073_632
TOKENIZER_BINARY_SHA256 = "ace4beb86d070aa841b0379b8146a26f8eac86a98d7374ba3fb22b3fddc12054"
LLAMA_CPP_BUILD = "build 12177, commit 6c01da627"
LLAMA_CPP_COMMIT = "6c01da6278ab6c69ed67d9124806b50d2b299ba7"
TOKENIZER_FLAGS = ("--stdin", "--no-bos", "--no-parse-special", "--ids", "--show-count")
DEFAULT_TOKENIZER_BINARY = ROOT / "var" / "tools" / "llama-b12177" / "llama-tokenize"
ENV_GGUF_PATH = "RIFT_GGUF_PATH"
ENV_TOKENIZER_BINARY = "RIFT_LLAMA_TOKENIZE"


class GGUFTokenizerError(RuntimeError):
    """The GGUF token counter is unavailable or returned something unverifiable."""


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _default_gguf_path() -> Path | None:
    configured = os.environ.get(ENV_GGUF_PATH)
    if configured:
        return Path(configured).expanduser()
    try:
        from scripts import model_setup

        candidate = model_setup.MODEL_PATH
    except Exception:  # pragma: no cover - model_setup is part of this repository
        return None
    return candidate if candidate.is_file() else None


class GGUFTokenCounter:
    """Counts tokens of an exact string with the frozen GGUF's own vocabulary."""

    def __init__(
        self,
        gguf_path: Path | str | None = None,
        tokenizer_binary: Path | str | None = None,
        *,
        timeout_seconds: float = 120.0,
    ):
        gguf = Path(gguf_path).expanduser() if gguf_path else _default_gguf_path()
        if gguf is None:
            raise GGUFTokenizerError(
                f"frozen GGUF not found: pass gguf_path or set {ENV_GGUF_PATH} "
                "(the file with SHA-256 " + GGUF_SHA256 + ")"
            )
        binary = Path(
            tokenizer_binary or os.environ.get(ENV_TOKENIZER_BINARY) or DEFAULT_TOKENIZER_BINARY
        ).expanduser()
        if not binary.is_file():
            raise GGUFTokenizerError(
                f"llama-tokenize not found at {binary}; run scripts/setup_gguf_tokenizer.py "
                f"or set {ENV_TOKENIZER_BINARY}"
            )
        if not gguf.is_file():
            raise GGUFTokenizerError(f"frozen GGUF not found: {gguf}")
        self.gguf_path = gguf.resolve()
        self.tokenizer_binary = binary.resolve()
        self.timeout_seconds = timeout_seconds
        self._cache: dict[str, int] = {}
        self.calls = 0
        self._verify_identity()

    def _verify_identity(self) -> None:
        if _sha256_file(self.tokenizer_binary) != TOKENIZER_BINARY_SHA256:
            raise GGUFTokenizerError("llama-tokenize differs from the pinned b12177 binary")
        try:
            version = subprocess.run(
                [str(self.tokenizer_binary), "--version"],
                capture_output=True,
                text=True,
                check=True,
                timeout=self.timeout_seconds,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise GGUFTokenizerError(f"llama-tokenize --version failed: {exc}") from exc
        if LLAMA_CPP_BUILD not in (version.stdout + version.stderr):
            raise GGUFTokenizerError(f"unexpected llama.cpp build; expected {LLAMA_CPP_BUILD!r}")
        if self.gguf_path.stat().st_size != GGUF_BYTES:
            raise GGUFTokenizerError("GGUF size differs from the frozen artifact")
        if _sha256_file(self.gguf_path) != GGUF_SHA256:
            raise GGUFTokenizerError("GGUF SHA-256 differs from the frozen artifact")

    def identity(self) -> dict[str, Any]:
        """Pinned identity recorded in retrieval traces."""
        return {
            "counter": "llama-tokenize vocab-only",
            "gguf_sha256": GGUF_SHA256,
            "gguf_bytes": GGUF_BYTES,
            "llama_cpp": LLAMA_CPP_BUILD,
            "llama_cpp_commit": LLAMA_CPP_COMMIT,
            "tokenizer_binary_sha256": TOKENIZER_BINARY_SHA256,
            "flags": list(TOKENIZER_FLAGS),
            "add_special": False,
            "parse_special": False,
        }

    def count_tokens(self, text: str) -> int:
        if not isinstance(text, str):
            raise TypeError("count_tokens expects a string")
        payload = text.encode("utf-8")
        key = hashlib.sha256(payload).hexdigest()
        if key in self._cache:
            return self._cache[key]
        try:
            completed = subprocess.run(
                [str(self.tokenizer_binary), "--model", str(self.gguf_path), *TOKENIZER_FLAGS],
                input=payload,
                capture_output=True,
                check=False,
                timeout=self.timeout_seconds,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise GGUFTokenizerError(f"llama-tokenize could not run: {exc}") from exc
        self.calls += 1
        if completed.returncode != 0:
            tail = completed.stderr.decode("utf-8", "replace")[-1000:]
            raise GGUFTokenizerError(f"llama-tokenize failed ({completed.returncode}): {tail}")
        try:
            lines = completed.stdout.decode("utf-8", "strict").strip().splitlines()
            if len(lines) != 2 or not lines[1].startswith("Total number of tokens: "):
                raise ValueError(f"unexpected output {completed.stdout[:200]!r}")
            token_ids = json.loads(lines[0])
            count = int(lines[1].split(":", 1)[1].strip())
            if not isinstance(token_ids, list) or len(token_ids) != count:
                raise ValueError("token id list and reported count disagree")
        except (ValueError, json.JSONDecodeError) as exc:
            raise GGUFTokenizerError(f"unparsable llama-tokenize answer: {exc}") from exc
        self._cache[key] = count
        return count


__all__ = [
    "GGUFTokenCounter",
    "GGUFTokenizerError",
    "GGUF_BYTES",
    "GGUF_SHA256",
    "LLAMA_CPP_BUILD",
    "TOKENIZER_BINARY_SHA256",
]
