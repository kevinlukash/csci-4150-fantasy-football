"""Demo of the three APIs: retrieve / player_features / explain.
Run first: python scripts/build_index.py --data data/sample
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fantasy_rag import FantasyRAG  # noqa: E402

rag = FantasyRAG.load("index")

print("=" * 60, "\n1) retrieve: semantic search")
for doc, score in rag.retrieve("which running back should I pick up on waivers?", k=3, season=2025, before_week=12):
    print(f"  {score:.3f}  [{doc.metadata.get('player')} W{doc.metadata.get('week')}] {doc.text[:90]}")

print("=" * 60, "\n2) player_features: features for the neural network (week 12)")
names = rag.feature_names()
for player in ["Marcus Hale", "Tyrell Banks", "Jordan Pike", "Leo Ortiz"]:
    f = rag.player_features(player, season=2025, week=12)
    readable = {n.replace("rag_", ""): round(float(v), 3) for n, v in zip(names, f) if not n.startswith("rag_emb_")}
    print(f"  {player:13s} dim={len(f)}  {readable}")

print("=" * 60, "\n3) explain: explain a prediction (no-LLM mode)")
print(rag.explain("Marcus Hale", season=2025, week=12, prediction="drop"))
