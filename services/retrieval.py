from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from schemas.novel import Chapter


@dataclass(frozen=True)
class RetrievalHit:
    chapter_id: str
    title: str
    score: int
    source_refs: list[str]


class LocalKeywordRetriever:
    def __init__(self, chapters: Iterable[Chapter]) -> None:
        self.chapters = list(chapters)

    def search(self, query: str, top_k: int = 5) -> list[RetrievalHit]:
        terms = [term for term in query.split() if term]
        scored: list[RetrievalHit] = []
        for chapter in self.chapters:
            score = sum(chapter.content.count(term) + chapter.title.count(term) for term in terms)
            if score > 0:
                scored.append(
                    RetrievalHit(
                        chapter_id=chapter.chapter_id,
                        title=chapter.title,
                        score=score,
                        source_refs=chapter.source_refs,
                    )
                )
        return sorted(scored, key=lambda item: item.score, reverse=True)[:top_k]

