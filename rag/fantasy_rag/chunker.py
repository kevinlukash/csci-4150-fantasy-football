"""Step 2: Chunking.

Why chunk?
- Embedding models have a limited input length (bge-small: ~512 tokens).
- In a long article only a sentence or two is relevant to a query; smaller chunks make retrieval more precise.

Strategy: split on paragraph/sentence boundaries; each chunk is at most chunk_size characters,
and neighboring chunks overlap by chunk_overlap characters.
"""
from __future__ import annotations

import re

from .loader import Document


def _split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?。！？])\s+|\n{2,}", text)
    return [p.strip() for p in parts if p.strip()]


def chunk_document(doc: Document, chunk_size: int, overlap: int) -> list[Document]:
    if len(doc.text) <= chunk_size:
        return [Document(doc.text, dict(doc.metadata))]

    chunks, current = [], ""
    for sent in _split_sentences(doc.text):
        # Hard-split a sentence that is longer than chunk_size
        while len(sent) > chunk_size:
            chunks.append(sent[:chunk_size])
            sent = sent[chunk_size - overlap:]
        if len(current) + len(sent) + 1 > chunk_size and current:
            chunks.append(current)
            current = current[-overlap:] + " " + sent if overlap else sent
        else:
            current = f"{current} {sent}".strip()
    if current:
        chunks.append(current)

    return [Document(c, dict(doc.metadata) | {"chunk": i}) for i, c in enumerate(chunks)]


def chunk_documents(docs: list[Document], chunk_size: int, overlap: int) -> list[Document]:
    out = []
    for d in docs:
        out.extend(chunk_document(d, chunk_size, overlap))
    return out
