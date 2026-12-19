"""Pipeline D branché sur l'adaptateur commun (scripts/experiment_adapter.py).

L'adaptateur fige modèle, paramètres, prompt système et schéma : D ne les modifie pas.
D change seulement (1) les démonstrations envoyées (retrieval dense) et (2) le contrôle
déterministe appliqué à la sortie.

Trois niveaux de sortie, toujours conservés :
  raw_output_text : texte brut du LLM ;
  raw_output      : sortie parsée, avant Guard (à évaluer séparément) ;
  guarded_output  : sortie finale de D (évaluée officiellement), ou null.
Les décisions du Guard restent dans `guard`. Rien n'est réparé silencieusement."""
import copy
import json
import time

from .guard import check_invariant, validate


def _demo(r):
    return {"example_id": r["example_id"], "query_text": r["query_text"], "gold_output": r["gold_output"]}


def _default_validate_output():
    from scripts.experiment_adapter import validate_output       # validateur commun, non modifié
    return validate_output


def run_d(request, *, reference_date, index, k, adapter, experiment_id, query_id,
          out_path=None, validate_output=None):
    validate_output = validate_output or _default_validate_output()
    t0 = time.perf_counter()
    hits = index.search(request, k)                 # requête = texte de la demande seul
    examples = [r for r, _ in hits]
    t1 = time.perf_counter()
    trace = adapter.run(request, experiment_id=experiment_id, condition="D", query_id=query_id,
                        reference_date=reference_date, demonstrations=[_demo(r) for r in examples])
    t2 = time.perf_counter()

    raw = trace.parsed_output
    guard, guarded, guarded_errors, violations = None, None, [], []
    status = trace.status
    if trace.schema_valid and isinstance(raw, dict):
        result = validate(raw, request, examples)
        guarded = copy.deepcopy(result["accepted"])
        guarded_errors = list(validate_output(guarded))
        violations = check_invariant(raw, guarded, result["rejected"])
        guard = {k_: result[k_] for k_ in ("rejected", "clarify", "evidence", "unverified")}
        if guarded_errors or violations:            # bug du Guard : visible, jamais réparé
            guarded, status = None, "guard_contract_error"
    t3 = time.perf_counter()

    ms = lambda a, b: round((b - a) * 1000, 3)
    record = {
        "experiment_id": experiment_id, "query_id": query_id, "condition": "D", "k": k,
        "status": status,
        "retrieved": [(r["example_id"], s) for r, s in hits],
        "raw_output_text": getattr(trace, "raw_model_response", None),
        "raw_output": raw,
        "guarded_output": guarded,
        "guarded_output_errors": guarded_errors,
        "invariant_violations": violations,
        "guard": guard,
        "adapter": {"status": trace.status, "schema_valid": trace.schema_valid,
                    "validation_errors": list(getattr(trace, "validation_errors", [])),
                    "prompt_version": getattr(trace, "prompt_version", None),
                    "prompt_hash": getattr(trace, "prompt_hash", None),
                    "model_name": getattr(trace, "model_name", None),
                    "generation_parameters": getattr(trace, "generation_parameters", None),
                    "selected_demo_ids": list(getattr(trace, "selected_demo_ids", []))},
        "latency_ms": {"retrieval": ms(t0, t1), "extraction": trace.latency_ms,
                       "guard": ms(t2, t3), "total": ms(t0, t3)},
    }
    if out_path:
        with open(out_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    return record
