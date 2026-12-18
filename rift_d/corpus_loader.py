"""Chargement et vérification du corpus RIFT (corpus/data/annotated_examples_v0.2.1.jsonl)."""
import hashlib
import json

SCHEMA_KEYS = ["destination", "travellers", "budget_per_person", "indicative_budget_per_person",
               "currency", "departure_after", "arrival_before", "direct_flight",
               "excluded_suppliers", "profiles", "origin", "trip_type", "departure_before",
               "return_after", "return_before"]
REQUIRED = ("example_id", "query_text", "gold_output", "source_split")


def sha256_file(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def load_corpus(path, expected_count=None):
    """Échoue plutôt que de filtrer (comme la spécification du corpus).
    Le hash du fichier se vérifie à part avec sha256_file : un checkout Windows
    peut convertir les fins de ligne et changer le hash sans changer le contenu."""
    records, seen = [], set()
    with open(path, encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError as e:
                raise ValueError(f"line {n}: invalid JSON ({e})")
            missing = [k for k in REQUIRED if k not in r]
            if missing:
                raise ValueError(f"line {n}: missing {missing}")
            if r["source_split"] != "train":
                raise ValueError(f"line {n}: source_split is {r['source_split']!r}, expected 'train'")
            if r["example_id"] in seen:
                raise ValueError(f"line {n}: duplicate example_id {r['example_id']}")
            if list(r["gold_output"]) != SCHEMA_KEYS:
                raise ValueError(f"line {n}: gold_output keys differ from the 15-field contract")
            seen.add(r["example_id"])
            records.append(r)
    if expected_count is not None and len(records) != expected_count:
        raise ValueError(f"{len(records)} records, expected {expected_count}")
    return records


def encoding_suspects(records):
    """Nombre de demandes contenant du texte doublement encodé (ex. 'Ã©' au lieu de 'é')."""
    return sum(1 for r in records if "Ã" in r["query_text"])
