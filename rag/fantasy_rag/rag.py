"""FantasyRAG: the single public entry point. Teammates only need this class.

    rag = FantasyRAG.build("data/raw")        # build the index (offline, once)
    rag.save("index")
    rag = FantasyRAG.load("index")            # afterwards, just load it

    rag.retrieve("Is the starting RB injured?", player="Marcus Hale", before_week=12)
    rag.player_features("Marcus Hale", season=2025, week=12)  # -> np.ndarray for the neural network (use A)
    rag.explain("Marcus Hale", season=2025, week=12, prediction="drop")  # -> explanation text (use B)
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable

import numpy as np

from .chunker import chunk_documents
from .config import RAGConfig
from .loader import Document, load_documents
from .store import VectorStore

# Probe descriptions used to build "semantic signal" features:
# how similar a player's recent text is to each description -> a value roughly in 0~1.
SIGNAL_PROBES = {
    "injury_risk": "player is injured, questionable, doubtful, out, or placed on injured reserve",
    "role_increase": "player is getting more snaps, more targets, more carries, promoted to starter",
    "role_decrease": "player is losing snaps, benched, demoted on the depth chart, splitting work",
    "positive_outlook": "favorable matchup, strong performance, breakout, recommended pickup or start",
    "negative_outlook": "tough matchup, poor performance, recommended to bench or drop",
}

# Common injury-report statuses -> score (0 = healthy, 1 = definitely out)
INJURY_STATUS = [
    (r"\b(injured reserve|IR|season[- ]ending|out for the season)\b", 1.0),
    (r"\bruled out\b|\bout\b", 0.9),
    (r"\bdoubtful\b", 0.75),
    (r"\bquestionable\b", 0.4),
    (r"\blimited\b", 0.25),
    (r"\b(full participant|cleared|activated)\b", 0.0),
]


class FantasyRAG:
    def __init__(self, store: VectorStore, cfg: RAGConfig, embedder=None):
        self.store = store
        self.cfg = cfg
        self._embedder = embedder
        self._probe_vecs: dict[str, np.ndarray] | None = None

    # ======================= Build / save / load =======================
    @classmethod
    def build(cls, data_dir: str | Path, cfg: RAGConfig | None = None) -> "FantasyRAG":
        cfg = cfg or RAGConfig()
        docs = load_documents(data_dir, cfg)
        if not docs:
            raise ValueError(f"No documents found in {data_dir}")
        chunks = chunk_documents(docs, cfg.chunk_size, cfg.chunk_overlap)
        rag = cls(VectorStore(np.zeros((0, 1)), []), cfg)
        vecs = rag._embed([c.text for c in chunks])
        rag.store = VectorStore(vecs, chunks)
        print(f"[FantasyRAG] {len(docs)} documents -> {len(chunks)} chunks, embedding dim {vecs.shape[1]}")
        return rag

    def save(self, path: str | Path) -> None:
        self.store.save(path)
        with open(Path(path) / "config.json", "w", encoding="utf-8") as f:
            json.dump(self.cfg.__dict__, f, indent=2, ensure_ascii=False)

    @classmethod
    def load(cls, path: str | Path) -> "FantasyRAG":
        with open(Path(path) / "config.json", encoding="utf-8") as f:
            cfg = RAGConfig(**json.load(f))
        return cls(VectorStore.load(path), cfg)

    # ======================= Embedding =======================
    @property
    def embedder(self):
        if self._embedder is None:
            from sentence_transformers import SentenceTransformer  # lazy import for faster startup
            self._embedder = SentenceTransformer(self.cfg.embedding_model)
        return self._embedder

    def _embed(self, texts: list[str]) -> np.ndarray:
        return np.asarray(self.embedder.encode(texts, normalize_embeddings=True, batch_size=64))

    @property
    def dim(self) -> int:
        return self.store.vectors.shape[1]

    # ======================= Retrieval (core) =======================
    def retrieve(
        self,
        query: str,
        k: int | None = None,
        player: str | None = None,
        season: int | None = None,
        before_week: int | None = None,
    ) -> list[tuple[Document, float]]:
        """Returns [(chunk, similarity), ...]

        before_week: only use text from BEFORE this week. Always set it when training the neural network,
        otherwise the model "peeks" at future news (data leakage) and test scores are inflated.
        """
        def where(m: dict) -> bool:
            if player and m.get("player", "").lower() != player.lower():
                return False
            if season is not None and m.get("season") not in (None, season):
                return False
            if before_week is not None and m.get("week") is not None and m["week"] >= before_week:
                return False
            return True

        q = self._embed([query])[0]
        return self.store.search(q, k or self.cfg.top_k, where)

    # ======================= Use A: features for the neural network =======================
    def feature_names(self) -> list[str]:
        return (
            [f"rag_emb_{i}" for i in range(self.dim)]
            + [f"rag_sig_{name}" for name in SIGNAL_PROBES]
            + ["rag_injury_status", "rag_num_docs"]
        )

    def player_features(self, player: str, season: int, week: int) -> np.ndarray:
        """Text features for this player for predicting week `week` (only uses text from before `week`).

        Fixed-length output = [mean embedding (dim) | semantic signals (5) | injury status (1) | doc count (1)]
        Returns all zeros when there is no text; the neural network handles that fine.
        """
        lo = week - self.cfg.feature_lookback_weeks
        idx = [
            i for i, d in enumerate(self.store.docs)
            if d.metadata.get("player", "").lower() == player.lower()
            and d.metadata.get("season") in (None, season)
            and (d.metadata.get("week") is None or lo <= d.metadata["week"] < week)
        ]
        n_sig = len(SIGNAL_PROBES)
        if not idx:
            return np.zeros(self.dim + n_sig + 2, dtype=np.float32)

        vecs = self.store.vectors[idx]
        mean_emb = vecs.mean(axis=0)
        mean_emb /= np.linalg.norm(mean_emb) + 1e-8

        probes = self._get_probe_vecs()
        signals = np.array([float((vecs @ probes[name]).max()) for name in SIGNAL_PROBES])

        # Injury status: the most severe status in the most recent week's text
        latest_week = max(self.store.docs[i].metadata.get("week", 0) for i in idx)
        latest_texts = [self.store.docs[i].text for i in idx
                        if self.store.docs[i].metadata.get("week", 0) == latest_week]
        injury = max((_injury_score(t) for t in latest_texts), default=0.0)

        num_docs = np.log1p(len(idx))  # log scale so large counts don't dominate
        return np.concatenate([mean_emb, signals, [injury, num_docs]]).astype(np.float32)

    def batch_features(self, rows: list[tuple[str, int, int]]) -> np.ndarray:
        """rows = [(player, season, week), ...] -> [N, feature_dim], ready to concatenate onto training data."""
        return np.stack([self.player_features(p, s, w) for p, s, w in rows])

    def _get_probe_vecs(self) -> dict[str, np.ndarray]:
        if self._probe_vecs is None:
            vecs = self._embed(list(SIGNAL_PROBES.values()))
            self._probe_vecs = dict(zip(SIGNAL_PROBES, vecs))
        return self._probe_vecs

    # ======================= Use B: explanation / generation =======================
    def build_prompt(self, player: str, season: int, week: int, prediction: str) -> tuple[str, list]:
        """Build the prompt sent to the LLM."""
        hits = self.retrieve(
            f"{player} injury status, role, usage, matchup outlook",
            player=player, season=season, before_week=week,
        )
        context = "\n\n".join(
            f"[{i + 1}] (week {d.metadata.get('week', '?')}, {d.metadata.get('source', 'unknown')}) {d.text}"
            for i, (d, _) in enumerate(hits)
        )
        prompt = (
            "You are a fantasy football assistant. Using ONLY the evidence below, explain in 2-4 sentences "
            f"why the model recommends: {prediction.upper()} {player} for week {week}. "
            "Cite evidence numbers like [1]. If the evidence is insufficient, say so.\n\n"
            f"Evidence:\n{context or '(no evidence found)'}"
        )
        return prompt, hits

    def explain(
        self,
        player: str,
        season: int,
        week: int,
        prediction: str,
        generator: Callable[[str], str] | None = None,
    ) -> str:
        """generator: any "prompt -> text" function (Claude, OpenAI, Ollama, ...).
        Without one, lists the retrieved evidence using a template (no LLM needed).
        """
        prompt, hits = self.build_prompt(player, season, week, prediction)
        if generator is not None:
            return generator(prompt)

        if not hits:
            return f"Recommendation: {prediction} {player} (week {week}). No relevant text evidence found."
        lines = [f"Recommendation: {prediction} {player} (week {week}). Evidence:"]
        for i, (d, score) in enumerate(hits, 1):
            lines.append(f"  [{i}] week {d.metadata.get('week', '?')} · {d.metadata.get('source', '')} · "
                         f"similarity {score:.2f}\n      {d.text[:200]}")
        return "\n".join(lines)

    def ask(
        self,
        question: str,
        generator: Callable[[str], str],
        k: int | None = None,
        player: str | None = None,
        season: int | None = None,
        before_week: int | None = None,
    ) -> tuple[str, list]:
        """Free-form Q&A: retrieve + generate, i.e. full RAG. Returns (answer, evidence used).

        Example: rag.ask("Who should I pick up at RB this week?", generator=ClaudeGenerator(), before_week=12)
        """
        hits = self.retrieve(question, k=k, player=player, season=season, before_week=before_week)
        context = "\n\n".join(
            f"[{i + 1}] ({d.metadata.get('player', '?')}, week {d.metadata.get('week', '?')}, "
            f"{d.metadata.get('source', 'unknown')}) {d.text}"
            for i, (d, _) in enumerate(hits)
        )
        prompt = f"Evidence:\n{context or '(no evidence found)'}\n\nQuestion: {question}"
        return generator(prompt), hits


def _injury_score(text: str) -> float:
    for pattern, score in INJURY_STATUS:
        if re.search(pattern, text, flags=re.IGNORECASE):
            return score
    return 0.0
