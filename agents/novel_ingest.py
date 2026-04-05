from __future__ import annotations

from pathlib import Path

from agents.base import BaseAgent
from schemas.common import NodeName
from schemas.novel import (
    Chapter,
    ChapterList,
    ContentStats,
    NovelIngestInput,
    NovelIngestOutput,
    NovelManifest,
    SourceMap,
    SourceMapEntry,
)
from services.parsing import detect_genres, extract_character_candidates, read_source_text, split_into_chapters, summarize_text


class NovelIngestAgent(BaseAgent):
    node_name = NodeName.novel_ingest
    prompt_filename = "novel_ingest.md"
    response_model = NovelIngestOutput

    def run(self, payload: NovelIngestInput) -> NovelIngestOutput:
        chapter_items: list[Chapter] = []
        source_entries: list[SourceMapEntry] = []
        all_text: list[str] = []
        chapter_counter = 1

        for source_file in payload.source_files:
            path = Path(source_file)
            text = read_source_text(path)
            all_text.append(text)
            for parsed in split_into_chapters(text):
                chapter_id = f"chapter_{chapter_counter:04d}"
                source_ref = f"{path.name}::{chapter_id}"
                chapter_items.append(
                    Chapter(
                        chapter_id=chapter_id,
                        chapter_no=chapter_counter,
                        title=parsed.title,
                        content=parsed.content,
                        summary=summarize_text(parsed.content, max_chars=100),
                        char_count=len(parsed.content),
                        source_refs=[source_ref],
                    )
                )
                source_entries.append(
                    SourceMapEntry(
                        source_ref=source_ref,
                        file_name=path.name,
                        chapter_id=chapter_id,
                        start_char=parsed.start_char,
                        end_char=parsed.end_char,
                    )
                )
                chapter_counter += 1

        merged_text = "\n\n".join(all_text).strip()
        first_source_name = Path(payload.source_files[0]).stem if payload.source_files else payload.novel_id
        manifest = NovelManifest(
            novel_id=payload.novel_id,
            title=first_source_name,
            author=None,
            source_language="zh-CN",
            genre_candidates=detect_genres(merged_text),
            total_chapters=len(chapter_items),
            total_chars=len(merged_text),
            synopsis=summarize_text(merged_text, max_chars=220),
            protagonist_candidates=extract_character_candidates(merged_text, top_k=4),
            source_warnings=(["篇幅较短，后续改编需补强中段事件密度"] if len(merged_text) < 4000 else []),
        )
        chapter_list = ChapterList(chapters=chapter_items)
        content_stats = ContentStats(
            total_files=len(payload.source_files),
            total_chapters=len(chapter_items),
            total_chars=len(merged_text),
            average_chapter_chars=max(1, len(merged_text) // max(1, len(chapter_items))),
            detected_encoding="utf-8",
        )
        return NovelIngestOutput(
            manifest=manifest,
            chapter_list=chapter_list,
            source_map=SourceMap(entries=source_entries),
            content_stats=content_stats,
        )

