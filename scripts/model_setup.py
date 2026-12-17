#!/usr/bin/env python3
"""Reproducibly download, verify and register the pinned RIFT GGUF."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "model" / "model_manifest.json"
MANIFEST = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
MODEL_DIR = ROOT / "models" / MANIFEST["name"]
MODEL_PATH = MODEL_DIR / MANIFEST["artifact"]["filename"]


class SetupError(RuntimeError):
    pass


def load_dotenv(path: Path | None = None) -> None:
    """Load simple KEY=VALUE entries without overriding the caller's environment."""
    path = path or ROOT / ".env"
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, separator, value = line.partition("=")
        if not separator or not key.strip():
            continue
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        os.environ.setdefault(key, value)


load_dotenv()


def validate_url(value: str | None, *, https_only: bool = False, base_only: bool = False) -> str:
    if not value or value != value.strip():
        raise SetupError("URL is missing or contains surrounding whitespace")
    parsed = urllib.parse.urlsplit(value)
    schemes = {"https"} if https_only else {"http", "https"}
    if parsed.scheme not in schemes or not parsed.hostname:
        scheme_text = "HTTPS" if https_only else "absolute HTTP(S)"
        raise SetupError(f"URL must be an absolute {scheme_text} URL")
    if parsed.username or parsed.password:
        raise SetupError("Credentials must not be embedded in URLs")
    if base_only and (parsed.query or parsed.fragment or parsed.path not in ("", "/")):
        raise SetupError("Base URL must not contain a path, query, or fragment")
    try:
        parsed.port
    except ValueError as exc:
        raise SetupError("URL contains an invalid port") from exc
    return value.rstrip("/")


def ollama_base_url() -> str:
    return validate_url(os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434"), base_only=True)


def configured_model() -> str:
    expected = MANIFEST["ollama_name"]
    configured = os.environ.get("OLLAMA_MODEL", expected)
    if configured not in (expected, expected + ":latest"):
        raise SetupError(f"OLLAMA_MODEL must be the pinned model {expected}; got {configured}")
    return expected


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_file(path: Path, expected: dict | None = None) -> None:
    expected = expected or MANIFEST["artifact"]
    path = Path(path)
    if not path.is_file():
        raise SetupError(f"GGUF missing: {path}")
    if path.stat().st_size != expected["bytes"]:
        raise SetupError(f"size mismatch: expected {expected['bytes']}, got {path.stat().st_size}")
    actual = sha256_file(path)
    if actual != expected["sha256"]:
        raise SetupError(f"SHA-256 mismatch: expected {expected['sha256']}, got {actual}")


def download(url: str | None) -> Path:
    target = MODEL_PATH
    if target.exists():
        verify_file(target)
        print(f"Verified existing model; skipped download: {target}")
        return target
    url = validate_url(url, https_only=True)
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(target.suffix + ".part")
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "RIFT-model-setup/1"})
        with urllib.request.urlopen(request, timeout=60) as response, part.open("wb") as output:
            while True:
                block = response.read(1024 * 1024)
                if not block:
                    break
                output.write(block)
        verify_file(part)
        part.replace(target)
    except SetupError:
        part.unlink(missing_ok=True)
        raise
    except (OSError, urllib.error.URLError) as exc:
        part.unlink(missing_ok=True)
        raise SetupError(f"Model download failed: {exc}") from exc
    print(f"Downloaded and verified {target}")
    return target


def api(path: str, payload: dict | None = None, timeout_seconds: float | None = None) -> dict:
    host = ollama_base_url()
    timeout = timeout_seconds or float(os.environ.get("OLLAMA_TIMEOUT_SECONDS", "180"))
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        host + path,
        data=data,
        headers={"Content-Type": "application/json"},
        method="GET" if data is None else "POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
        raise SetupError(f"Ollama API unavailable at {host}: {exc}") from exc


def check_runtime() -> str:
    cli = shutil.which("ollama")
    if not cli:
        raise SetupError("Ollama CLI is not installed or is not on PATH")
    result = subprocess.run([cli, "--version"], check=False, capture_output=True, text=True)
    expected = str(MANIFEST["ollama"]["version"])
    actual = result.stdout + result.stderr
    match = re.search(r"(?<![0-9])([0-9]+\.[0-9]+\.[0-9]+)(?![0-9])", actual)
    if result.returncode or not match or match.group(1) != expected:
        raise SetupError(f"Expected Ollama CLI {expected}; got {actual.strip()!r}")
    server = api("/api/version").get("version")
    if server != expected:
        raise SetupError(f"Expected Ollama server {expected}; got {server!r}")
    return cli


def same_name(actual: str, expected: str) -> bool:
    return actual in (expected, expected + ":latest")


def named_model(name: str) -> dict | None:
    return next(
        (item for item in api("/api/tags").get("models", []) if same_name(item.get("name", ""), name)),
        None,
    )


def parse_parameters(raw: str) -> dict[str, str]:
    result = {}
    for line in raw.splitlines():
        key, separator, value = line.strip().partition(" ")
        if separator:
            result[key] = value.strip()
    return result


def normalized_number(value: str | int | float) -> float:
    return float(value)


def generation_options() -> dict:
    settings = MANIFEST["ollama"]["generation"]
    seed = int(os.environ.get("OLLAMA_SEED", settings["seed"]))
    if seed != settings["seed"]:
        raise SetupError(f"OLLAMA_SEED must equal pinned seed {settings['seed']}")
    return {
        "temperature": settings["temperature"],
        "seed": settings["seed"],
        "repeat_penalty": settings["repeat_penalty"],
        "top_k": settings["top_k"],
        "top_p": settings["top_p"],
    }


def _write_modelfile(details: dict, model_dir: Path, artifact_name: str) -> Path:
    template = details.get("template") or ""
    if not template.strip():
        raise SetupError("Ollama base model exposes no prompt template")
    template_hash = hashlib.sha256(template.encode("utf-8")).hexdigest()
    expected_hash = MANIFEST["ollama"]["template_sha256"]
    if template_hash != expected_hash:
        raise SetupError(f"Template SHA-256 mismatch: expected {expected_hash}, got {template_hash}")
    system = (details.get("system") or "").strip()
    if '"""' in template or '"""' in system:
        raise SetupError("Unsupported triple quote in Ollama template/system")

    raw_parameters = parse_parameters(details.get("parameters") or "")
    expected = MANIFEST["ollama"]["generation"]
    sampling_defaults = expected
    # The GGUF was registered with the base model's parameters. Refuse drift in
    # these defaults; inference also sends these values explicitly to /api/chat.
    for key in ("repeat_penalty", "top_k", "top_p"):
        if key in raw_parameters and normalized_number(raw_parameters[key]) != normalized_number(sampling_defaults[key]):
            raise SetupError(
                f"Base Modelfile parameter {key} mismatch: expected {sampling_defaults[key]}, "
                f"got {raw_parameters[key]}"
            )
        raw_parameters[key] = str(sampling_defaults[key])

    lines = [
        f"# RIFT pinned model; source template {MANIFEST['base_model']['template_source']}",
        f"FROM ./{artifact_name}",
        f'TEMPLATE """{template}"""',
    ]
    if system:
        lines.append(f'SYSTEM """{system}"""')
    for key, value in raw_parameters.items():
        lines.append(f"PARAMETER {key} {value}")
    target = model_dir / "Modelfile.finetuned"
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


def make_modelfile() -> Path:
    check_runtime()
    base = MANIFEST["base_model"]["template_source"]
    expected_base = MANIFEST["base_model"]["template_source_digest"]
    found = named_model(base)
    if found is None:
        raise SetupError(f"Template model {base} is missing; pull it, then retry")
    if found.get("digest") != expected_base:
        raise SetupError(
            f"Template model digest mismatch: expected {expected_base}, got {found.get('digest')}"
        )
    details = api("/api/show", {"model": base})
    return _write_modelfile(details, MODEL_DIR, MANIFEST["artifact"]["filename"])


def verify_registered_model() -> dict:
    name = configured_model()
    found = named_model(name)
    expected = MANIFEST["ollama"]["model_digest"]
    if not found:
        raise SetupError(f"Expected model {name} is missing; no fallback is allowed")
    actual = found.get("digest")
    if actual != expected:
        raise SetupError(
            f"Registered model digest mismatch: expected {expected}, got {actual}. "
            "Do not use this model for RIFT."
        )
    return found


def register() -> None:
    cli = check_runtime()
    configured_model()
    modelfile = make_modelfile()
    env = os.environ.copy()
    # Make the CLI operate against the same Ollama endpoint as the HTTP checks.
    env["OLLAMA_HOST"] = ollama_base_url()
    subprocess.run(
        [cli, "create", MANIFEST["ollama_name"], "-f", modelfile.name],
        cwd=MODEL_DIR,
        env=env,
        check=True,
    )
    verify_registered_model()
    print(f"Registered and verified {MANIFEST['ollama_name']}")


def smoke() -> None:
    check_runtime()
    name = configured_model()
    verify_registered_model()
    generation = generation_options()
    result = api(
        "/api/chat",
        {
            "model": name,
            "messages": [{"role": "user", "content": 'Reply with exactly this JSON: {"ok":true}'}],
            "format": "json",
            "options": generation,
            "stream": MANIFEST["ollama"]["generation"]["stream"],
        },
    )
    if not same_name(result.get("model", ""), name):
        raise SetupError(f"Wrong model served: {result.get('model')!r}")
    try:
        output = json.loads(result.get("message", {}).get("content", ""))
    except json.JSONDecodeError as exc:
        raise SetupError("Smoke inference did not return JSON") from exc
    if output != {"ok": True}:
        raise SetupError(f"Unexpected smoke output: {output!r}")
    print(f"Inference passed using {name}")


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("download", "verify", "register", "smoke"))
    parser.add_argument("--url", default=os.environ.get("RIFT_GGUF_URL"))
    args = parser.parse_args(argv)
    try:
        if args.action == "download":
            download(args.url)
        elif args.action == "verify":
            verify_file(MODEL_PATH)
            print(f"SHA-256 verified: {MANIFEST['artifact']['sha256']}")
        elif args.action == "register":
            verify_file(MODEL_PATH)
            register()
        else:
            smoke()
    except (SetupError, subprocess.CalledProcessError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
