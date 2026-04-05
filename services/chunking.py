from __future__ import annotations

from schemas.novel import Chapter


def chunk_text(text: str, max_chars: int = 2000, overlap: int = 200) -> list[str]:
    if len(text) <= max_chars:
        return [text]

    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + max_chars)
        chunks.append(text[start:end])
        if end == len(text):
            break
        start = max(0, end - overlap)
    return chunks


def chunk_chapters(chapters: list[Chapter], max_chars: int = 4000) -> list[list[Chapter]]:
    grouped: list[list[Chapter]] = []
    current: list[Chapter] = []
    current_chars = 0

    for chapter in chapters:
        if current and current_chars + chapter.char_count > max_chars:
            grouped.append(current)
            current = []
            current_chars = 0
        current.append(chapter)
        current_chars += chapter.char_count

    if current:
        grouped.append(current)
    return grouped

