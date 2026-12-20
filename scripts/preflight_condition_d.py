#!/usr/bin/env python3
"""Static / simulated preflight of condition D. It runs NO inference and does not open the test split.

    var/venv-c/bin/python -m scripts.preflight_condition_d [--gguf-path PATH] [--check-gguf-hash]

It reuses ``protocol_common.verify_frozen_protocol`` (model manifest, prompt, schema, generation options, frozen
corpus, Ollama CLI version, split metadata) and adds what is specific to D: the Guard identity, the structural
identity of D's retrieval with B's, the deterministic self-test of the Guard on fixed synthetic requests, and the
protections of the retrieval corpus. ``ollama --version`` is the only external command; no model is loaded.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from scripts import protocol_common as common

ROOT = Path(__file__).resolve().parents[1]
SELF_TEST = (
    ("Lyon vers Rome pour 4 personnes. 500 euros par personne. Calanqua ne me dérange pas.",
     {"origin": "Lyon", "destination": "Rome", "travellers": 4, "budget_per_person": 500,
      "excluded_suppliers": ["Calanqua"]},
     {"origin": "unverified", "destination": "supported", "travellers": "supported",
      "budget_per_person": "supported", "excluded_suppliers": "unsupported"}),
)


def d_checks() -> list[dict[str, Any]]:
    from rift_d import guard
    from rift_d.corpus_loader import CANONICAL_SHA256, canonical_digest, load_canonical_corpus, retrieval_view
    from scripts import condition_d_pipeline as d, dense_retrieval as b, dense_retriever, experiment_adapter

    out: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        out.append({"check": name, "ok": bool(ok), "detail": detail})

    identity = guard.guard_identity()
    check("guard identity declared", identity["guard_version"] == guard.GUARD_VERSION and len(identity["guard_sha256"]) == 64,
          f"{identity['guard_version']} {identity['guard_sha256']}")
    check("D parameters carry the guard identity", d.guard_configuration()["guard_sha256"] == identity["guard_sha256"],
          "guard_configuration() is part of static_description() and of parameters_sha256")
    check("D is B plus the Guard (subclass, retrieval not overridden)",
          issubclass(d.ConditionDPipeline, b.ConditionBPipeline) and not {"_persist", "retrieve"} & set(vars(d.ConditionDPipeline)),
          "ConditionDPipeline(ConditionBPipeline)")
    check("adapter accepts condition D", "D" in experiment_adapter.CONDITIONS, str(experiment_adapter.CONDITIONS))
    check("shared Dense, Top-20", dense_retriever.E5_MODEL_ID == "intfloat/multilingual-e5-base",
          f"{dense_retriever.E5_MODEL_ID}@{dense_retriever.E5_REVISION}")
    corpus_path = dense_retriever.DEFAULT_CORPUS_PATH
    sha, size = canonical_digest(corpus_path)
    check("rift_d loader agrees with the frozen corpus constant",
          sha == CANONICAL_SHA256 == dense_retriever.FROZEN_CORPUS_SHA256, sha)
    records = load_canonical_corpus(str(ROOT))
    ids = [r["example_id"] for r in records]
    check("corpus: 1250 unique train records, nothing filtered",
          len(records) == dense_retriever.FROZEN_CORPUS_RECORDS == len(set(ids))
          and all(r["source_split"] == "train" for r in records), f"{len(records)} records")
    check("retrieval view exposes no gold", all(set(v) == {"example_id", "query_text"} for v in retrieval_view(records)),
          "example_id and query_text only")
    runs = []
    for request, draft, expected in SELF_TEST:
        base = {k: None for k in ("destination", "travellers", "budget_per_person", "indicative_budget_per_person",
                                  "departure_after", "arrival_before", "trip_type", "departure_before", "return_after",
                                  "return_before", "origin")}
        base.update(currency="EUR", direct_flight="any", excluded_suppliers=[], profiles=[])
        base.update(draft)
        first = guard.validate(dict(base), request, (), "2028-03-06")
        second = guard.validate(dict(base), request, (), "2028-03-06")
        runs.append(first == second and all(first["field_status"][f] == s for f, s in expected.items()))
    check("guard self-test: deterministic and expected statuses", all(runs), f"{len(runs)} synthetic request(s)")
    return out


def run(*, gguf_path: Path | None = None, check_gguf_hash: bool = False) -> dict[str, Any]:
    with common.forbid_test_split():
        checks = common.verify_frozen_protocol(gguf_path=gguf_path, check_gguf_hash=check_gguf_hash)
        checks += d_checks()
    failed = [c for c in checks if not c["ok"]]
    return {"preflight": "condition D (static/simulated, no inference)", "ok": not failed, "failed": len(failed),
            "checks": checks}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--gguf-path", type=Path)
    parser.add_argument("--check-gguf-hash", action="store_true")
    args = parser.parse_args(argv)
    report = run(gguf_path=args.gguf_path, check_gguf_hash=args.check_gguf_hash)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
