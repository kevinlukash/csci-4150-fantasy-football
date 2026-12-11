"""Build the RAG index.

Usage:
    python scripts/build_index.py                       # reads data/raw by default, saves to index/
    python scripts/build_index.py --data data/sample    # use the sample data
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fantasy_rag import FantasyRAG, RAGConfig  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument("--data", default="data/raw")
parser.add_argument("--out", default="index")
parser.add_argument("--model", default=None, help="override the embedding model, e.g. BAAI/bge-small-zh-v1.5")
args = parser.parse_args()

cfg = RAGConfig()
if args.model:
    cfg.embedding_model = args.model

rag = FantasyRAG.build(args.data, cfg)
rag.save(args.out)
print(f"[FantasyRAG] Index saved to {args.out}/")
