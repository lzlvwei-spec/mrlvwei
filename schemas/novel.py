from __future__ import annotations

from pydantic import Field

from schemas.common import StrictBaseModel


class NovelManifest(StrictBaseModel):
    novel_id: str
    title: str
    author: str | None = None
    source_language: str
    genre_candidates: list[str] = Field(default_factory=list)
    total_chapters: int = Field(ge=1)
    total_chars: int = Field(ge=1)
    synopsis: str
    protagonist_candidates: list[str] = Field(default_factory=list)
    source_warnings: list[str] = Field(default_factory=list)


class Chapter(StrictBaseModel):
    chapter_id: str
    chapter_no: int = Field(ge=1)
    title: str
    content: str
    summary: str
    char_count: int = Field(ge=1)
    source_refs: list[str] = Field(default_factory=list)


class ChapterList(StrictBaseModel):
    chapters: list[Chapter] = Field(default_factory=list, min_length=1)


class SourceMapEntry(StrictBaseModel):
    source_ref: str
    file_name: str
    chapter_id: str | None = None
    start_char: int = Field(ge=0)
    end_char: int = Field(ge=0)


class SourceMap(StrictBaseModel):
    entries: list[SourceMapEntry] = Field(default_factory=list, min_length=1)


class ContentStats(StrictBaseModel):
    total_files: int = Field(ge=1)
    total_chapters: int = Field(ge=1)
    total_chars: int = Field(ge=1)
    average_chapter_chars: int = Field(ge=1)
    detected_encoding: str = "utf-8"


class NovelIngestInput(StrictBaseModel):
    novel_id: str
    source_files: list[str] = Field(default_factory=list, min_length=1)


class NovelIngestOutput(StrictBaseModel):
    manifest: NovelManifest
    chapter_list: ChapterList
    source_map: SourceMap
    content_stats: ContentStats

