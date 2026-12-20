"""Context-window contract of the RIFT protocol: one explicit ``num_ctx`` and a blocking pre-call check.

Why this exists: neither the model manifest nor the adapter pins ``num_ctx``, so the effective context
depended on the Ollama server's default. Conditions B and C add up to 2000 demonstration tokens to the
prompt; a too-small default would truncate them silently (and only for B/C). This module makes the
window explicit and refuses any call that would not fit.

* ``NUM_CTX`` is the single value sent to Ollama (``options.num_ctx``) for conditions A, B and C. It
  is recorded in every protocol manifest. It is injected by :func:`guarded_api`, a wrapper installed
  around ``model_setup.api`` in each run's process; no protected module is edited.
* ``prompt_tokens`` is counted with the frozen GGUF vocabulary (``GGUFTokenCounter``, no fallback) on the
  chat-formatted prompt as Ollama renders it for this model (the Qwen2.5 template of the Modelfile), plus
  the serialized output schema. Special tokens are counted as plain text (the counter never parses
  them), which over-estimates a few tokens per message and the schema (grammar, not context): the
  count is a conservative upper bound.
* ``NUM_PREDICT`` (``options.num_predict``) caps the answer at exactly ``RESERVED_GENERATION_TOKENS``, so the reserve
  used by the check is a limit Ollama enforces, not only a budget. An answer that reaches it ends with
  ``done_reason = "length"``, which the official consolidation refuses.
* The check is ``prompt_tokens + RESERVED_GENERATION_TOKENS <= NUM_CTX``. A failure raises
  :class:`ContextBudgetError` (a ``model_setup.SetupError``) before any request is sent; the adapter
  records it as a failed generation, the run is then refused by the official consolidation.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from scripts import model_setup

# Set from the measurement documented in PROTOCOL.md (``python -m scripts.run_protocol measure-context``).
NUM_CTX = 4096
RESERVED_GENERATION_TOKENS = 1024
NUM_PREDICT = RESERVED_GENERATION_TOKENS  # the answer cap IS the reserve: prompt + answer <= num_ctx by construction
MODEL_NATIVE_CONTEXT = 32768  # qwen2.context_length read from the frozen GGUF header


class ContextBudgetError(model_setup.SetupError):
    """The prompt does not fit the context window; nothing was sent to the model."""


def render_chat_prompt(messages: Sequence[Mapping[str, str]]) -> str:
    """The prompt text of the Qwen2.5 chat template (Modelfile) for system/user messages."""
    parts = []
    for message in messages:
        if message["role"] not in ("system", "user"):
            raise ValueError(f"unsupported role for the context check: {message['role']!r}")
        parts.append(f"<|im_start|>{message['role']}\n{message['content']}<|im_end|>\n")
    parts.append("<|im_start|>assistant\n")
    return "".join(parts)


def schema_text(schema: Any) -> str:
    return json.dumps(schema, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def count_prompt_tokens(messages: Sequence[Mapping[str, str]], schema: Any, counter) -> dict[str, int]:
    chat = counter.count_tokens(render_chat_prompt(messages))
    out = counter.count_tokens(schema_text(schema)) if schema is not None else 0
    return {"chat_tokens": chat, "schema_tokens": out, "prompt_tokens": chat + out}


def check_context(messages, schema, counter, *, num_ctx: int = NUM_CTX,
                  reserved: int = RESERVED_GENERATION_TOKENS) -> dict[str, Any]:
    """Count and check; return the measurement. Raise :class:`ContextBudgetError` when it does not fit."""
    counts = count_prompt_tokens(messages, schema, counter)
    measurement = {**counts, "reserved_generation_tokens": reserved, "num_ctx": num_ctx,
                   "required_tokens": counts["prompt_tokens"] + reserved,
                   "messages_sha256": hashlib.sha256(json.dumps(messages, sort_keys=True, ensure_ascii=False).encode()).hexdigest()}
    measurement["fits"] = measurement["required_tokens"] <= num_ctx
    if not measurement["fits"]:
        raise ContextBudgetError(
            f"prompt needs {counts['prompt_tokens']} tokens + {reserved} reserved for the answer = "
            f"{measurement['required_tokens']} > num_ctx {num_ctx}; the prompt is never truncated"
        )
    return measurement


def response_metrics(response: Any) -> dict[str, Any]:
    """What Ollama says about the call it served (None when the field is absent)."""
    if not isinstance(response, dict):
        return {"prompt_eval_count": None, "eval_count": None, "done_reason": None}
    return {key: response.get(key) for key in ("prompt_eval_count", "eval_count", "done_reason")}


def guarded_api(real_api: Callable[..., Any], counter, *, num_ctx: int = NUM_CTX,
                reserved: int = RESERVED_GENERATION_TOKENS, log_path: Path | None = None) -> Callable[..., Any]:
    """Wrap ``model_setup.api``: check every chat request, send it with ``options.num_ctx`` and
    ``options.num_predict`` (= ``reserved``), log the answer's counters.

    The log gets one ``request`` entry per checked request, then one ``response`` entry carrying Ollama's
    own ``prompt_eval_count``, ``eval_count`` and ``done_reason`` (or an ``api_error`` entry if the call
    raised). These are what lets the consolidation check, from the files alone, that nothing was cut.
    """

    def api(path, payload=None, *args, **kwargs):
        if path != "/api/chat" or not isinstance(payload, dict) or "messages" not in payload:
            return real_api(path, payload, *args, **kwargs)
        try:
            measurement = check_context(payload["messages"], payload.get("format"), counter,
                                        num_ctx=num_ctx, reserved=reserved)
        except ContextBudgetError as exc:
            _log(log_path, {"type": "rejected", "fits": False, "error": str(exc)})
            raise
        _log(log_path, {"type": "request", **measurement})
        sent = dict(payload)
        sent["options"] = {**payload.get("options", {}), "num_ctx": num_ctx, "num_predict": reserved}
        try:
            response = real_api(path, sent, *args, **kwargs)
        except Exception as exc:
            _log(log_path, {"type": "api_error", "messages_sha256": measurement["messages_sha256"],
                            "error": f"{type(exc).__name__}: {exc}"})
            raise
        _log(log_path, {"type": "response", "messages_sha256": measurement["messages_sha256"],
                        "chat_tokens": measurement["chat_tokens"], "prompt_tokens": measurement["prompt_tokens"],
                        "num_ctx": num_ctx, **response_metrics(response)})
        return response

    return api


def _log(path: Path | None, entry: Mapping[str, Any]) -> None:
    if path is None:
        return
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry, sort_keys=True) + "\n")


def summarize_log(path: Path) -> dict[str, Any]:
    """Aggregate of a run's ``context_checks.jsonl``; recomputable from the file alone.

    ``violations`` lists every response that shows a cut or an under-estimate: ``done_reason`` other than
    ``stop`` (e.g. ``length``), ``prompt_eval_count + eval_count > num_ctx``, or a ``prompt_eval_count``
    above our own upper bound ``chat_tokens`` (the count would then not be an upper bound).
    ``responses_without_token_counts`` is reported, not blocking: Ollama may omit ``prompt_eval_count`` when
    the prompt prefix is served from its cache.
    """
    entries = ([json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
               if Path(path).is_file() else [])
    kind = lambda e: e.get("type", "request" if e.get("fits", True) else "rejected")  # noqa: E731
    requests = [e for e in entries if kind(e) in ("request", "rejected")]
    responses = [e for e in entries if kind(e) == "response"]
    sizes = [e["required_tokens"] for e in entries if "required_tokens" in e]
    violations: list[str] = []
    for entry in responses:
        label = entry.get("messages_sha256", "?")[:12]
        if entry.get("done_reason") != "stop":
            violations.append(f"{label}: done_reason={entry.get('done_reason')!r}")
        prompt_eval, eval_count = entry.get("prompt_eval_count"), entry.get("eval_count")
        if isinstance(prompt_eval, int) and isinstance(eval_count, int) and prompt_eval + eval_count > entry.get("num_ctx", NUM_CTX):
            violations.append(f"{label}: prompt_eval_count {prompt_eval} + eval_count {eval_count} > num_ctx")
        if isinstance(prompt_eval, int) and isinstance(entry.get("chat_tokens"), int) and prompt_eval > entry["chat_tokens"]:
            violations.append(f"{label}: prompt_eval_count {prompt_eval} > counted upper bound {entry['chat_tokens']}")
    totals = [e["prompt_eval_count"] + e["eval_count"] for e in responses
              if isinstance(e.get("prompt_eval_count"), int) and isinstance(e.get("eval_count"), int)]
    return {
        "checked_requests": len(requests),
        "rejected_requests": sum(kind(e) == "rejected" for e in requests),
        "max_required_tokens": max(sizes, default=None),
        "max_prompt_tokens": max((e["prompt_tokens"] for e in entries if "prompt_tokens" in e and kind(e) == "request"), default=None),
        "responses_logged": len(responses),
        "api_errors": sum(kind(e) == "api_error" for e in entries),
        "done_reasons": dict(sorted({r: sum(e.get("done_reason") == r for e in responses)
                                     for r in {e.get("done_reason") for e in responses}}.items(), key=lambda kv: str(kv[0]))),
        "responses_without_token_counts": sum(not (isinstance(e.get("prompt_eval_count"), int) and isinstance(e.get("eval_count"), int))
                                              for e in responses),
        "max_prompt_eval_count": max((e["prompt_eval_count"] for e in responses if isinstance(e.get("prompt_eval_count"), int)), default=None),
        "max_total_tokens": max(totals, default=None),
        "violations": len(violations),
        "violation_details": violations[:5],
    }


def context_configuration() -> dict[str, Any]:
    """The context settings recorded in every manifest (one source for A, B and C)."""
    return {"num_ctx": NUM_CTX, "reserved_generation_tokens": RESERVED_GENERATION_TOKENS, "num_predict": NUM_PREDICT,
            "model_native_context": MODEL_NATIVE_CONTEXT,
            "counting": "GGUFTokenCounter on the Qwen2.5 chat-formatted prompt + serialized output schema (conservative upper bound)"}


__all__ = ["ContextBudgetError", "NUM_CTX", "RESERVED_GENERATION_TOKENS", "check_context", "context_configuration",
           "count_prompt_tokens", "guarded_api", "render_chat_prompt", "response_metrics", "summarize_log"]
