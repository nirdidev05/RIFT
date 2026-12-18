"""Retrieval dense. Seul `query_text` est embeddé (politique du corpus : query-only).

ATTENTION : D doit utiliser EXACTEMENT le même retriever que B (plan d'expérience). Ce module
est un point de départ : à remplacer par le retriever commun dès qu'il existe, en gardant
l'interface `search(query, k) -> [(record, score)]`."""
import hashlib
import json
import math
import os
import urllib.request


def make_ollama_embedder(model, host="http://localhost:11434"):
    """Embedder Ollama (/api/embed). Non testé ici."""
    def embed(texts):
        body = json.dumps({"model": model, "input": list(texts)}).encode("utf-8")
        req = urllib.request.Request(f"{host}/api/embed", data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.load(r)["embeddings"]
    return embed


def _unit(v):
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


class DenseIndex:
    def __init__(self, records, vectors, embed):
        self.records, self.vectors, self.embed = records, vectors, embed

    @classmethod
    def build(cls, records, embed, model_id, cache_path=None, batch_size=32):
        texts = [r["query_text"] for r in records]
        key = hashlib.sha256(("\n".join(texts) + "|" + model_id).encode("utf-8")).hexdigest()
        if cache_path and os.path.exists(cache_path):
            with open(cache_path, encoding="utf-8") as fh:
                cached = json.load(fh)
            if cached.get("key") == key:
                return cls(records, cached["vectors"], embed)
        vectors = []
        for i in range(0, len(texts), batch_size):
            vectors += [_unit(v) for v in embed(texts[i:i + batch_size])]
        if cache_path:
            with open(cache_path, "w", encoding="utf-8") as fh:
                json.dump({"key": key, "vectors": vectors}, fh)
        return cls(records, vectors, embed)

    def search(self, query, k):
        """[(record, score)] par score décroissant, égalités départagées par example_id."""
        q = _unit(self.embed([query])[0])
        scored = [(sum(a * b for a, b in zip(q, v)), r) for r, v in zip(self.records, self.vectors)]
        scored.sort(key=lambda t: (-t[0], t[1]["example_id"]))
        return [(r, s) for s, r in scored[:k]]
