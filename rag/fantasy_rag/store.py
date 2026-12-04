"""Step 3: Vector store.

Stores the embedding of every chunk as one matrix [N, dim].
Retrieval = cosine similarity between the query vector and every chunk vector; return the top k.

Up to a few hundred thousand chunks, brute-force numpy search is fast enough; FAISS isn't needed.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .loader import Document


class VectorStore:
    def __init__(self, vectors: np.ndarray, docs: list[Document]):
        assert len(vectors) == len(docs)
        self.vectors = vectors.astype(np.float32)  # already L2-normalized
        self.docs = docs

    def search(self, query_vec: np.ndarray, k: int = 5, where=None) -> list[tuple[Document, float]]:
        """where: optional filter metadata -> bool, e.g. only one player, or only before a given week."""
        idx = np.arange(len(self.docs))
        if where is not None:
            idx = np.array([i for i in idx if where(self.docs[i].metadata)], dtype=int)
            if len(idx) == 0:
                return []
        scores = self.vectors[idx] @ query_vec          # for normalized vectors, dot product = cosine similarity
        order = np.argsort(-scores)[:k]
        return [(self.docs[idx[i]], float(scores[i])) for i in order]

    # ---------- Save / load ----------
    def save(self, path: str | Path) -> None:
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)
        np.save(path / "vectors.npy", self.vectors)
        with open(path / "docs.jsonl", "w", encoding="utf-8") as f:
            for d in self.docs:
                f.write(json.dumps({"text": d.text, "metadata": d.metadata}, ensure_ascii=False) + "\n")

    @classmethod
    def load(cls, path: str | Path) -> "VectorStore":
        path = Path(path)
        vectors = np.load(path / "vectors.npy")
        with open(path / "docs.jsonl", encoding="utf-8") as f:
            docs = [Document(**json.loads(line)) for line in f]
        return cls(vectors, docs)
