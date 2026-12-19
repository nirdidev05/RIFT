"""Common demonstration packer for RIFT conditions B and C (reconstructed).

The packer receives an ALREADY RANKED sequence and never reorders it. It knows nothing about how
the ranking was produced (Dense Top-20 for B, RRF for C...). Rules, identical to the packing
behaviour of the B branch (``pack_demonstrations``) and frozen in ``C_PREPARATION.md``:

* at most 5 accepted demonstrations, global budget 2,000 tokens;
* complete demonstrations only, never truncated;
* a demonstration that does not fit the remaining budget is skipped and the next candidate is
  tried; packing stops at 5 accepted demonstrations or at the end of the list;
* the budget is checked on the exact concatenation of the serialized blocks (newline included),
  never on a sum of per-demonstration counts, because token boundaries change at joins.

Strict gold separation: ``gold_output`` is only requested from the ``GoldSource`` for a candidate
that the packer visits, after the order is final. ``FrozenCorpusGoldStore`` keeps the raw corpus
lines and decodes a gold object lazily, on ``get``, so no gold value is materialized by indexing,
retrieval or fusion.

Serialization is the one of ``scripts/experiment_adapter.py`` (key order, ``ensure_ascii=False``,
compact separators, delimiter neutralization with the adapter's own function, escaped chevrons,
newline per block); :func:`assert_matches_adapter_prompt` proves at run time that the counted text
is byte-identical to the demonstrations region of the prompt the adapter will send.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Mapping, Protocol, Sequence

from scripts import experiment_adapter
from scripts.dense_retriever import (
    DEFAULT_CORPUS_PATH,
    FROZEN_CORPUS_RECORDS,
    FROZEN_CORPUS_SHA256,
    _load_retrieval_fields,
)

MAX_DEMOS = 5
MAX_DEMO_TOKENS = 2000
DEMONSTRATIONS_MARKER = (
    "Selected demonstrations (input/output examples; not additional travel requests):\n"
)


class DemoPackingError(RuntimeError):
    """A packing precondition failed; nothing is approximated or repaired."""


class RankedCandidate(Protocol):
    example_id: str


class TokenCounter(Protocol):
    """Authoritative counter (the frozen GGUF vocabulary) applied to an exact string."""

    def count_tokens(self, text: str) -> int: ...


class GoldSource(Protocol):
    """Separate store consulted by identifier, only while packing."""

    def get(self, example_id: str) -> Mapping[str, Any]: ...


@dataclass(frozen=True)
class PackDecision:
    """Why a visited candidate was accepted or skipped (no gold content)."""

    example_id: str
    tokens_if_added: int
    accepted: bool


@dataclass(frozen=True)
class PackedDemos:
    demonstrations: list[dict[str, Any]]
    accepted_ids: list[str]
    skipped_ids: list[str]
    decisions: tuple[PackDecision, ...]
    token_count: int
    concatenated_text: str
    block_sha256: str
    max_demos: int
    max_tokens: int


class FrozenCorpusGoldStore:
    """Hash-verified, lazily decoded gold store over the frozen corpus file."""

    def __init__(self, corpus_path: Path | str = DEFAULT_CORPUS_PATH):
        path = Path(corpus_path)
        if not path.is_file():
            raise DemoPackingError(f"frozen corpus does not exist: {path}")
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != FROZEN_CORPUS_SHA256:
            raise DemoPackingError(
                f"frozen corpus SHA-256 mismatch: expected {FROZEN_CORPUS_SHA256}, got {digest}"
            )
        self._lines: dict[str, bytes] = {}
        for number, line in enumerate((l for l in raw.splitlines() if l.strip()), start=1):
            # Only example_id and query_text are decoded here; the gold value is skipped.
            example_id = _load_retrieval_fields(line.decode("utf-8"), number).example_id
            if example_id in self._lines:
                raise DemoPackingError(f"duplicate example_id in corpus: {example_id}")
            self._lines[example_id] = line
        if len(self._lines) != FROZEN_CORPUS_RECORDS:
            raise DemoPackingError(
                f"expected {FROZEN_CORPUS_RECORDS} records, got {len(self._lines)}"
            )

    def get(self, example_id: str) -> Mapping[str, Any]:
        try:
            line = self._lines[example_id]
        except KeyError:
            raise DemoPackingError(f"unknown example_id in gold store: {example_id}") from None
        gold = json.loads(line.decode("utf-8")).get("gold_output")
        if not isinstance(gold, dict):
            raise DemoPackingError(f"{example_id}: gold_output must be a JSON object")
        return gold

    def __contains__(self, example_id: object) -> bool:
        return example_id in self._lines

    def __len__(self) -> int:
        return len(self._lines)


def serialize_demo(example_id: str, query_text: str, gold_output: Mapping[str, Any]) -> str:
    """One demonstration block, exactly as ``experiment_adapter._prompt_text`` writes it."""
    encoded = json.dumps(
        {
            "example_id": example_id,
            "query_text": experiment_adapter._neutralise_delimiters(query_text),
            "gold_output": gold_output,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return encoded.replace("<", "\\u003c").replace(">", "\\u003e") + "\n"


def pack_demonstrations(
    ranked: Sequence[RankedCandidate],
    *,
    candidate_texts: Mapping[str, str],
    gold_source: GoldSource,
    token_counter: TokenCounter,
    max_demos: int = MAX_DEMOS,
    max_tokens: int = MAX_DEMO_TOKENS,
) -> PackedDemos:
    """Pack up to ``max_demos`` complete demonstrations, in the received order, within the budget."""
    for name, value in (("max_demos", max_demos), ("max_tokens", max_tokens)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise DemoPackingError(f"{name} must be a non-negative integer")
    ids = [candidate.example_id for candidate in ranked]
    if len(set(ids)) != len(ids):
        raise DemoPackingError("the ranked list contains duplicate example_id values")

    demonstrations: list[dict[str, Any]] = []
    accepted_ids: list[str] = []
    skipped_ids: list[str] = []
    decisions: list[PackDecision] = []
    concatenated = ""
    used_tokens = 0

    for candidate in ranked:
        if len(accepted_ids) >= max_demos:
            break
        example_id = candidate.example_id
        if example_id not in candidate_texts:
            raise DemoPackingError(f"missing query_text for ranked candidate {example_id}")
        query_text = candidate_texts[example_id]
        gold_output = gold_source.get(example_id)  # first and only gold access, after ranking
        block = serialize_demo(example_id, query_text, gold_output)
        trial = concatenated + block
        count = token_counter.count_tokens(trial)
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise DemoPackingError(f"token counter returned an invalid count: {count!r}")
        if count <= max_tokens:
            demonstrations.append(
                {"example_id": example_id, "query_text": query_text, "gold_output": gold_output}
            )
            accepted_ids.append(example_id)
            concatenated = trial
            used_tokens = count
            decisions.append(PackDecision(example_id, count, True))
        else:
            skipped_ids.append(example_id)
            decisions.append(PackDecision(example_id, count, False))

    return PackedDemos(
        demonstrations=demonstrations,
        accepted_ids=accepted_ids,
        skipped_ids=skipped_ids,
        decisions=tuple(decisions),
        token_count=used_tokens,
        concatenated_text=concatenated,
        block_sha256=hashlib.sha256(concatenated.encode("utf-8")).hexdigest(),
        max_demos=max_demos,
        max_tokens=max_tokens,
    )


def demonstrations_region(messages: Sequence[Mapping[str, str]]) -> str:
    """The demonstrations text inside the user message built by the adapter ('' when empty)."""
    content = messages[1]["content"]
    if DEMONSTRATIONS_MARKER not in content:
        return ""
    return content.split(DEMONSTRATIONS_MARKER, 1)[1].split("</knowledge_context>", 1)[0]


def assert_matches_adapter_prompt(
    packed: PackedDemos, query_text: str, reference_date: date | str
) -> None:
    """Fail unless the counted text is byte-identical to what the adapter will send."""
    messages = experiment_adapter.build_messages(query_text, reference_date, packed.demonstrations)
    if demonstrations_region(messages) != packed.concatenated_text:
        raise DemoPackingError(
            "the counted demonstration text differs from the demonstrations region of the "
            "adapter prompt"
        )


__all__ = [
    "DEMONSTRATIONS_MARKER",
    "DemoPackingError",
    "FrozenCorpusGoldStore",
    "GoldSource",
    "MAX_DEMOS",
    "MAX_DEMO_TOKENS",
    "PackDecision",
    "PackedDemos",
    "TokenCounter",
    "assert_matches_adapter_prompt",
    "demonstrations_region",
    "pack_demonstrations",
    "serialize_demo",
]
