"""Text cleaning utilities for RAG."""

import re


def clean_text(text: str) -> str:
    """Normalize whitespace and collapse repeated blank lines."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def clean_chunk(chunk: str) -> str:
    return chunk.strip()