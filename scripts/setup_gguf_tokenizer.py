#!/usr/bin/env python3
"""Install the pinned vocabulary-only GGUF tokenizer used to count demonstration tokens.

Reconstructed from the method validated in phases 2.3.6 and 2.3.6.1: the official llama.cpp
``b12177`` release (the revision bundled with Ollama 0.40.16), tool ``llama-tokenize``. Nothing is
run before the archive and the binary match the SHA-256 values recorded during that validation.
Only macOS arm64 hashes are pinned; any other platform stops with an explicit error.

    python3 scripts/setup_gguf_tokenizer.py            # installs into var/tools/llama-b12177
"""

from __future__ import annotations

import argparse
import hashlib
import platform
import sys
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALL_ROOT = ROOT / "var" / "tools"
RELEASE_TAG = "b12177"
ARCHIVE_NAME = "llama-b12177-bin-macos-arm64.tar.gz"
ARCHIVE_URL = f"https://github.com/ggml-org/llama.cpp/releases/download/{RELEASE_TAG}/{ARCHIVE_NAME}"
ARCHIVE_SHA256 = "618c2cbbe89338501d293488de52143f5d9173d4a63e932a1dc7ea5777d2fcb5"
ARCHIVE_BYTES = 16_694_718
BINARY_SHA256 = "ace4beb86d070aa841b0379b8146a26f8eac86a98d7374ba3fb22b3fddc12054"
DEFAULT_BINARY = INSTALL_ROOT / f"llama-{RELEASE_TAG}" / "llama-tokenize"


class TokenizerSetupError(RuntimeError):
    pass


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def install(destination: Path = INSTALL_ROOT) -> Path:
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise TokenizerSetupError(
            "only the macOS arm64 llama.cpp b12177 hashes are pinned; refusing to install on "
            f"{sys.platform}/{platform.machine()}"
        )
    binary = destination / f"llama-{RELEASE_TAG}" / "llama-tokenize"
    if binary.is_file() and _sha256(binary) == BINARY_SHA256:
        print(f"already installed and verified: {binary}")
        return binary
    destination.mkdir(parents=True, exist_ok=True)
    archive = destination / ARCHIVE_NAME
    if not archive.is_file() or _sha256(archive) != ARCHIVE_SHA256:
        part = archive.with_suffix(archive.suffix + ".part")
        try:
            with urllib.request.urlopen(ARCHIVE_URL, timeout=120) as response, part.open("wb") as out:
                while True:
                    block = response.read(1024 * 1024)
                    if not block:
                        break
                    out.write(block)
        except OSError as exc:
            part.unlink(missing_ok=True)
            raise TokenizerSetupError(f"download failed: {exc}") from exc
        if part.stat().st_size != ARCHIVE_BYTES or _sha256(part) != ARCHIVE_SHA256:
            part.unlink(missing_ok=True)
            raise TokenizerSetupError("downloaded archive does not match the pinned SHA-256")
        part.replace(archive)
    with tarfile.open(archive, "r:gz") as bundle:
        bundle.extractall(destination, filter="data")  # rejects absolute paths and traversal
    if not binary.is_file():
        raise TokenizerSetupError(f"archive did not contain {binary.relative_to(destination)}")
    if _sha256(binary) != BINARY_SHA256:
        raise TokenizerSetupError("llama-tokenize binary does not match the pinned SHA-256")
    print(f"installed and verified: {binary}")
    return binary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, default=INSTALL_ROOT)
    args = parser.parse_args(argv)
    try:
        install(args.destination)
    except TokenizerSetupError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
