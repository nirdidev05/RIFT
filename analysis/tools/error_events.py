#!/usr/bin/env python3
"""Error events of the four official RIFT runs, with OBJECTIVE (automatic, reproducible) tags. READ-ONLY.

An *error event* is one wrong field cluster of one query in one condition. Field clusters follow the nine request
families named in the mission (``destination, travellers, budget, dates, origin, direct_flight, excluded_suppliers,
trip_type, profiles``) plus ``currency`` (no error observed).

Automatic tags (no judgement involved):

``kind``            official taxonomy of the scorer: invented / incorrect / omitted;
``date_pattern``    for date fields with both values filled: ``year_only`` (same month and day, other year),
                    ``day_shift`` (within 7 days) or ``other_date``;
``in_demo_output``  the predicted (filled, wrong) value, or one list element of it, appears in the gold output of one of
                    the demonstrations that were shown to the model (B, C, D; same equality as the Guard's
                    ``_equals_example``). It is an ASSOCIATION, never proof that the model copied it;
``other_field``     the predicted wrong value equals the reference value of another field of the same query
                    (candidate field confusion);
``guard``           D only: status given by the Guard to the field of the raw output, whether the Guard reset it,
                    and whether the raw value was already correct.

Nothing here reads the test split: the validation view of CoalitionTravel, the frozen retrieval corpus (the 1250
TRAIN examples used as demonstrations) and the run artifacts are the only inputs.
"""

from __future__ import annotations

import json
import os
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

sys.dont_write_bytecode = True
REPO = Path(os.environ["RIFT_REPO"]).resolve()
SOURCE_ROOT = Path(os.environ["RIFT_COALITIONTRAVEL_ROOT"]).resolve()
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts import protocol_common as common  # noqa: E402
from scripts import protocol_consolidate as consolidate  # noqa: E402
from scripts import run_condition_c_validation as shared  # noqa: E402
from scripts.demo_packer import FrozenCorpusGoldStore  # noqa: E402
from scripts.dense_retriever import DEFAULT_CORPUS_PATH  # noqa: E402

RUNS = {
    "A": REPO / "runs/condition_a/rift-official-20261220-a",
    "B": REPO / "runs/condition_b/rift-official-20261220-b",
    "C": REPO / "runs/condition_c/rift-official-20261220-c",
    "D": REPO / "runs/condition_d/rift-d-vs-b-validation-1",
}
CONDITIONS = ("A", "B", "C", "D")
CLUSTERS = {
    "dates": ("departure_after", "departure_before", "arrival_before", "return_after", "return_before"),
    "destination": ("destination",),
    "origin": ("origin",),
    "travellers": ("travellers",),
    "profiles": ("profiles",),
    "budget": ("budget_per_person", "indicative_budget_per_person"),
    "currency": ("currency",),
    "direct_flight": ("direct_flight",),
    "excluded_suppliers": ("excluded_suppliers",),
    "trip_type": ("trip_type",),
}
FIELD_TO_CLUSTER = {f: c for c, fs in CLUSTERS.items() for f in fs}
DATE_FIELDS = CLUSTERS["dates"]


def _empty(value) -> bool:
    return value in (None, [], "")


def _canon(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def date_pattern(reference, predicted) -> str | None:
    try:
        r, p = date.fromisoformat(reference), date.fromisoformat(predicted)
    except (TypeError, ValueError):
        return None
    if (r.month, r.day) == (p.month, p.day) and r.year != p.year:
        return f"year_only({p.year - r.year:+d})"
    delta = (p - r).days
    if abs(delta) <= 7:
        return f"day_shift({delta:+d})"
    return "other_date"


def in_demo_output(field, value, demo_golds) -> bool:
    """Same equality as ``rift_d.guard._equals_example`` (a list matches when one element is shared)."""
    for gold in demo_golds:
        g = gold.get(field)
        if isinstance(value, list) and isinstance(g, list):
            if any(v in g for v in value):
                return True
        elif g == value:
            return True
    return False


def load_everything():
    """Records, scorer, runs, scored entries (guarded view for D) and the demonstration gold store."""
    records, info = shared.load_eval_records(SOURCE_ROOT, "validation")
    ct = shared.load_coalitiontravel(SOURCE_ROOT)
    scorer = consolidate.make_official_scorer(ct)
    runs = {c: consolidate.load_run(p) for c, p in RUNS.items()}
    entries = {c: consolidate.score_condition(c, runs[c], records, scorer) for c in CONDITIONS}
    gold_store = FrozenCorpusGoldStore(DEFAULT_CORPUS_PATH if Path(DEFAULT_CORPUS_PATH).is_absolute() else REPO / DEFAULT_CORPUS_PATH)
    return records, info, scorer, runs, entries, gold_store


def build_events(records, runs, entries, gold_store):
    """Return (events, parse_failures). ``events`` is a list of dicts, one per (condition, query, cluster)."""
    by_id = {r["id"]: r for r in records}
    events, failures = [], []
    for c in CONDITIONS:
        for entry in entries[c]:
            qid, record = entry["id"], by_id[entry["id"]]
            if entry["status"] != common.SUCCESS:
                failures.append({"condition": c, "id": qid, "case_type": record["case_type"], "status": entry["status"], "detail": entry["status_detail"]})
                continue
            if entry["score"]["exact"]:
                continue
            row = entry["row"]
            predicted, expected = row["parsed_output"], record["expected"]
            demo_golds = [dict(gold_store.get(i)) for i in (row.get("accepted_ids") or [])] if c != "A" else []
            raw = row.get("raw_output") if c == "D" else None
            guard = row.get("guard") if c == "D" else None
            wrong_by_cluster: dict[str, list] = defaultdict(list)
            for field, ok in entry["score"]["fields"].items():
                if ok:
                    continue
                want, got = expected.get(field), predicted.get(field)
                tag = {"field": field, "kind": entry["score"]["kinds"][field], "expected": want, "predicted": got}
                if field in DATE_FIELDS and want and got:
                    tag["date_pattern"] = date_pattern(want, got)
                if not _empty(got) and c != "A":
                    tag["in_demo_output"] = in_demo_output(field, got, demo_golds)
                other = [g for g, v in expected.items() if g != field and not _empty(v) and _canon(v) == _canon(got) and not _empty(got)]
                if other and field not in DATE_FIELDS:  # equal dates in two date fields are a normal 'single day' encoding
                    tag["other_field"] = other
                if c == "D" and guard is not None:
                    status = (guard.get("field_status") or {}).get(field)
                    raw_value = (raw or {}).get(field)
                    tag["guard"] = {"status": status, "reset_by_guard": field in (guard.get("rejected") or {}),
                                    "reason": (guard.get("rejected") or {}).get(field),
                                    "note": ((guard.get("evidence") or {}).get(field) or {}).get("note"),
                                    "raw_value": raw_value, "raw_was_correct": _canon(raw_value) == _canon(want)}
                wrong_by_cluster[FIELD_TO_CLUSTER[field]].append(tag)
            for cluster, tags in wrong_by_cluster.items():
                events.append({"condition": c, "id": qid, "case_type": record["case_type"], "cluster": cluster, "fields": tags})
    return events, failures


def summarize_unique(events):
    """Group events by (query, cluster) and list which conditions show it."""
    unique: dict[tuple, dict] = {}
    for e in events:
        key = (e["id"], e["cluster"])
        u = unique.setdefault(key, {"id": e["id"], "cluster": e["cluster"], "case_type": e["case_type"], "conditions": {}})
        u["conditions"][e["condition"]] = e["fields"]
    return unique


if __name__ == "__main__":  # exploration helper: print the unique events
    with common.forbid_test_split():
        records, info, scorer, runs, entries, gold_store = load_everything()
        events, failures = build_events(records, runs, entries, gold_store)
    unique = summarize_unique(events)
    print(f"events={len(events)} unique(query,cluster)={len(unique)} parse_failures={len(failures)}")
    print(Counter(e['cluster'] for e in events))
    for (qid, cluster), u in sorted(unique.items()):
        print("-" * 90)
        print(qid, u["case_type"], cluster, "conds=" + "".join(sorted(u["conditions"])))
        for c, tags in sorted(u["conditions"].items()):
            def short(t):
                extra = []
                if t.get("date_pattern"):
                    extra.append(t["date_pattern"])
                if t.get("in_demo_output"):
                    extra.append("IN_DEMO")
                if t.get("other_field"):
                    extra.append("OTHER=" + ",".join(t["other_field"]))
                if t.get("guard"):
                    g = t["guard"]
                    extra.append(f"G:{g['status']}{'/RESET' if g['reset_by_guard'] else ''}{'/rawOK' if g['raw_was_correct'] else ''}")
                s = json.dumps(t["predicted"], ensure_ascii=False)
                return f"{t['field']}[{t['kind']}] ref={json.dumps(t['expected'], ensure_ascii=False)[:60]} got={s[:60]} " + " ".join(extra)
            print(f"   {c}: " + " | ".join(short(t) for t in tags))
