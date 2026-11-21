"""Document chunking for RAG."""

from dataclasses import dataclass


@dataclass
class Chunk:
    text: str
    index: int
    metadata: dict


class Chunker:
    def __init__(self, chunk_size: int = 1000, overlap: int = 150) -> None:
        self.chunk_size = chunk_size
        self.overlap = overlap

    def chunk(self, text: str, metadata: dict | None = None) -> list[Chunk]:
        text = (text or "").strip()
        if not text:
            return []
        meta = dict(metadata or {})
        chunks: list[Chunk] = []
        start = 0
        idx = 0
        length = len(text)
        while start < length:
            end = min(start + self.chunk_size, length)
            piece = text[start:end].strip()
            if piece:
                chunks.append(Chunk(text=piece, index=idx, metadata=meta))
                idx += 1
            if end >= length:
                break
            start = max(end - self.overlap, start + 1)
        return chunks