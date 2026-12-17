#!/usr/bin/env python3
"""Pinned GGUF download, integrity verification and Ollama registration; Python stdlib only."""
import argparse, hashlib, json, os, shutil, subprocess, sys, urllib.error, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = json.loads((ROOT / "model/model_manifest.json").read_text())
MODEL_DIR = ROOT / "models" / MANIFEST["name"]
MODEL_PATH = MODEL_DIR / MANIFEST["artifact"]["filename"]
BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")


class SetupError(RuntimeError):
    pass


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_file(path, expected=None):
    expected = expected or MANIFEST["artifact"]
    path = Path(path)
    if not path.is_file():
        raise SetupError(f"GGUF missing: {path}")
    if path.stat().st_size != expected["bytes"]:
        raise SetupError(f"size mismatch: expected {expected['bytes']}, got {path.stat().st_size}")
    actual = sha256_file(path)
    if actual != expected["sha256"]:
        raise SetupError(f"SHA-256 mismatch: expected {expected['sha256']}, got {actual}")


def download(url):
    if MODEL_PATH.exists():
        verify_file(MODEL_PATH)
        print(f"Verified existing model; skipped download: {MODEL_PATH}")
        return
    if not url:
        raise SetupError("No artifact host is configured. Owner must publish the exact GGUF and set RIFT_GGUF_URL.")
    if not url.startswith("https://"):
        raise SetupError("RIFT_GGUF_URL must use HTTPS")
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    part = MODEL_PATH.with_suffix(".gguf.part")
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "RIFT-model-setup/1"})
        with urllib.request.urlopen(request, timeout=60) as response, part.open("wb") as target:
            while True:
                block = response.read(1024 * 1024)
                if not block:
                    break
                target.write(block)
        verify_file(part)
        part.replace(MODEL_PATH)
    except Exception:
        part.unlink(missing_ok=True)
        raise
    print(f"Downloaded and verified {MODEL_PATH}")


def api(path, payload=None, timeout_seconds=30):
    data = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(BASE_URL + path, data=data,
        headers={"Content-Type": "application/json"}, method="GET" if data is None else "POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
            return json.loads(response.read().decode())
    except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
        raise SetupError(f"Ollama API unavailable at {BASE_URL}: {exc}") from exc


def check_runtime():
    cli = shutil.which("ollama")
    if not cli:
        raise SetupError("Ollama CLI is not installed or is not on PATH")
    result = subprocess.run([cli, "--version"], capture_output=True, text=True)
    expected = MANIFEST["ollama"]["version"]
    if result.returncode or expected not in result.stdout + result.stderr:
        raise SetupError(f"Expected Ollama {expected}; got {(result.stdout + result.stderr).strip()!r}")


def tags():
    return api("/api/tags").get("models", [])


def same_name(actual, expected):
    return actual == expected or actual == expected + ":latest"

def named_model(name):
    return next((item for item in tags() if same_name(item.get("name", ""), name)), None)


def make_modelfile():
    check_runtime()
    base = MANIFEST["base_model"]["template_source"]
    expected_base = MANIFEST["base_model"]["template_source_digest"]
    found = named_model(base)
    if found is None:
        raise SetupError(f"Template model {base} is missing; pull it, then retry")
    if found.get("digest") != expected_base:
        raise SetupError(f"Template model digest mismatch: expected {expected_base}, got {found.get('digest')}")
    details = api("/api/show", {"model": base})
    template = details.get("template") or ""
    actual_template = hashlib.sha256(template.encode()).hexdigest()
    expected_template = MANIFEST["ollama"]["template_sha256"]
    if not template or actual_template != expected_template:
        raise SetupError(f"Template SHA-256 mismatch: expected {expected_template}, got {actual_template}")
    if '"""' in template:
        raise SetupError("Unsupported triple quote in Ollama template")
    lines = ["# RIFT pinned model", f"FROM {MODEL_PATH.resolve()}", f'TEMPLATE """{template}"""']
    system = (details.get("system") or "").strip()
    if system:
        lines.append(f'SYSTEM """{system}"""')
    for raw in (details.get("parameters") or "").splitlines():
        if raw.strip():
            key, _, value = raw.strip().partition(" ")
            lines.append(f"PARAMETER {key} {value.strip()}")
    target = MODEL_DIR / "Modelfile.finetuned"
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


def register():
    check_runtime()
    modelfile = make_modelfile()
    cli = shutil.which("ollama")
    name = MANIFEST["ollama_name"]
    subprocess.run([cli, "create", name, "-f", str(modelfile)], check=True)
    found = named_model(name)
    expected = MANIFEST["ollama"]["model_digest"]
    if not found or found.get("digest") != expected:
        raise SetupError(f"Registered model digest mismatch: expected {expected}, got {found and found.get('digest')}")
    print(f"Registered exact Ollama model {name}: {expected}")


def smoke():
    check_runtime()
    name = MANIFEST["ollama_name"]
    found = named_model(name)
    if not found:
        raise SetupError(f"Expected model {name} is missing; no fallback is allowed")
    expected = MANIFEST["ollama"]["model_digest"]
    if found.get("digest") != expected:
        raise SetupError(f"Model digest mismatch for {name}")
    result = api("/api/chat", {
        "model": name,
        "messages": [{"role": "user", "content": 'Reply with exactly this JSON: {"ok":true}'}],
        "format": "json",
        "options": {"temperature": 0, "seed": 0},
        "stream": False,
    }, timeout_seconds=float(os.environ.get("OLLAMA_TIMEOUT_SECONDS", "180")))
    if not same_name(result.get("model", ""), name):
        raise SetupError(f"Wrong model served: {result.get('model')!r}")
    try:
        output = json.loads(result.get("message", {}).get("content", ""))
    except json.JSONDecodeError as exc:
        raise SetupError("Smoke inference did not return JSON") from exc
    if output != {"ok": True}:
        raise SetupError(f"Unexpected smoke output: {output!r}")
    print(f"Inference passed using {name}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("download", "verify", "register", "smoke"))
    parser.add_argument("--url", default=os.environ.get("RIFT_GGUF_URL"))
    args = parser.parse_args()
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
