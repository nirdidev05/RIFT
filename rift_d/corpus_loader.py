"""Chargement et vérification du corpus RIFT (corpus/data/annotated_examples_v0.2.1.jsonl)."""
import hashlib
import json
import os

SCHEMA_KEYS = ["destination", "travellers", "budget_per_person", "indicative_budget_per_person",
               "currency", "departure_after", "arrival_before", "direct_flight",
               "excluded_suppliers", "profiles", "origin", "trip_type", "departure_before",
               "return_after", "return_before"]
REQUIRED = ("example_id", "query_text", "gold_output", "source_split")
CANONICAL_PATH = "corpus/data/annotated_examples_v0.2.1.jsonl"
CANONICAL_COUNT = 1250
CANONICAL_BYTES = 1011050
CANONICAL_SHA256 = "a12829c7a2edadc19730e8f0b71c9503c133f6c561b38bed77a9a7603c3ec42b"


def sha256_file(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def canonical_digest(path):
    """(sha256, octets) du fichier avec fins de ligne normalisées en LF. Le corpus canonique est en LF :
    un checkout Windows (CRLF) donnerait sinon un faux désaccord sur un contenu identique."""
    with open(path, "rb") as fh:
        data = fh.read().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest(), len(data)


def load_canonical_corpus(root="."):
    """Charge le corpus gelé en vérifiant par défaut chemin, nombre de lignes, taille et SHA-256.
    Toute divergence est une erreur : jamais de filtrage silencieux."""
    path = os.path.join(root, CANONICAL_PATH)
    if not os.path.exists(path):
        raise FileNotFoundError(f"{CANONICAL_PATH} introuvable sous {os.path.abspath(root)}")
    digest, size = canonical_digest(path)
    if digest != CANONICAL_SHA256 or size != CANONICAL_BYTES:
        raise ValueError(f"corpus non canonique : sha256={digest} octets={size} "
                         f"(attendu {CANONICAL_SHA256}, {CANONICAL_BYTES} octets)")
    return load_corpus(path, expected_count=CANONICAL_COUNT)


def retrieval_view(records):
    """Ce que le retrieval a le droit de voir : example_id et query_text, jamais gold_output."""
    return [{"example_id": r["example_id"], "query_text": r["query_text"]} for r in records]


def gold_lookup(records):
    """{example_id: gold_output}. À n'utiliser qu'APRÈS le gel du classement (sérialisation des
    démonstrations, mesure de la contamination), jamais pour indexer, encoder ou classer."""
    return {r["example_id"]: r["gold_output"] for r in records}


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
