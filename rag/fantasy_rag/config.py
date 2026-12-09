"""All tunable parameters in one place. Teammates only need to look at this file when merging."""
from dataclasses import dataclass, field


@dataclass
class RAGConfig:
    # ---- Embedding model ----
    # bge-small-en for English NFL text (384 dims, fast even on CPU).
    # For Chinese text, switch to "BAAI/bge-small-zh-v1.5".
    embedding_model: str = "BAAI/bge-small-en-v1.5"

    # ---- Chunking ----
    chunk_size: int = 600       # max characters per chunk
    chunk_overlap: int = 80     # characters shared by neighboring chunks, so sentences aren't cut off

    # ---- Retrieval ----
    top_k: int = 5

    # ---- Column mapping for loading data (edit here if your CSV columns differ) ----
    # key = name used inside this module, value = column name in your CSV
    columns: dict = field(default_factory=lambda: {
        "text": "text",        # required: body text
        "player": "player",    # player name
        "team": "team",
        "season": "season",
        "week": "week",        # week number (key field for preventing data leakage)
        "source": "source",    # source: news / injury_report / analysis ...
    })

    # ---- Features for the neural network ----
    # how many past weeks of text to use when computing player features
    feature_lookback_weeks: int = 2
