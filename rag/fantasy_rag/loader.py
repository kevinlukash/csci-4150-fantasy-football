"""Step 1: load raw documents -> a uniform list of Document objects.

Supports .csv / .jsonl / .txt / .md files under data/raw/.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .config import RAGConfig


@dataclass
class Document:
    text: str
    metadata: dict = field(default_factory=dict)  # player / team / season / week / source ...


def _clean_meta(row: dict, cfg: RAGConfig) -> dict:
    meta = {}
    for key, col in cfg.columns.items():
        if key == "text":
            continue
        val = row.get(col)
        if val is None or (isinstance(val, float) and pd.isna(val)):
            continue
        if key in ("season", "week"):
            val = int(val)
        meta[key] = val
    return meta


def load_documents(data_dir: str | Path, cfg: RAGConfig | None = None) -> list[Document]:
    cfg = cfg or RAGConfig()
    data_dir = Path(data_dir)
    text_col = cfg.columns["text"]
    docs: list[Document] = []

    for path in sorted(data_dir.rglob("*")):
        suffix = path.suffix.lower()
        if suffix == ".csv":
            df = pd.read_csv(path)
            if text_col not in df.columns:
                raise ValueError(f"{path} is missing the text column '{text_col}'; update the column mapping in config.columns")
            for row in df.to_dict("records"):
                text = str(row[text_col]).strip()
                if text:
                    docs.append(Document(text, _clean_meta(row, cfg) | {"file": path.name}))
        elif suffix == ".jsonl":
            with open(path, encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        row = json.loads(line)
                        docs.append(Document(str(row[text_col]), _clean_meta(row, cfg) | {"file": path.name}))
        elif suffix in (".txt", ".md"):
            text = path.read_text(encoding="utf-8").strip()
            if text:
                docs.append(Document(text, {"file": path.name}))

    return docs
