"""Pipeline D branché sur l'adaptateur commun (scripts/experiment_adapter.py).

L'adaptateur fige modèle, paramètres, prompt système et schéma : D ne les modifie pas.
D change seulement (1) les démonstrations envoyées (retrieval dense) et (2) le contrôle
déterministe appliqué à la sortie.

    from scripts.experiment_adapter import ExperimentAdapter
    adapter = ExperimentAdapter()
    rec = run_d(request, reference_date="2028-01-10", index=index, k=K, adapter=adapter,
                experiment_id="rift-d-dev-001", query_id="q001", out_path="runs/d_guard.jsonl")
"""
import json
import time

from .guard import validate


def _demo(r):
    return {"example_id": r["example_id"], "query_text": r["query_text"], "gold_output": r["gold_output"]}


def run_d(request, *, reference_date, index, k, adapter, experiment_id, query_id, out_path=None):
    t0 = time.perf_counter()
    hits = index.search(request, k)                 # requête = texte de la demande seul
    examples = [r for r, _ in hits]
    t1 = time.perf_counter()
    trace = adapter.run(request, experiment_id=experiment_id, condition="D", query_id=query_id,
                        reference_date=reference_date, demonstrations=[_demo(r) for r in examples])
    t2 = time.perf_counter()
    guard = None
    if trace.schema_valid and isinstance(trace.parsed_output, dict):
        guard = validate(trace.parsed_output, request, examples)
    t3 = time.perf_counter()
    ms = lambda a, b: round((b - a) * 1000, 3)
    record = {"experiment_id": experiment_id, "query_id": query_id, "condition": "D", "k": k,
              "retrieved": [(r["example_id"], s) for r, s in hits],
              "adapter_status": trace.status, "schema_valid": trace.schema_valid,
              "parsed_output": trace.parsed_output, "guard": guard,
              "latency_ms": {"retrieval": ms(t0, t1), "extraction": trace.latency_ms,
                             "guard": ms(t2, t3), "total": ms(t0, t3)}}
    if out_path:
        with open(out_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    return record
