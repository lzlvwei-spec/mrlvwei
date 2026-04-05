from __future__ import annotations

import pytest
from pydantic import ValidationError

from schemas.novel import NovelManifest
from schemas.script import DialogueLine
from schemas.season import EpisodeCard


def test_novel_manifest_is_strict():
    manifest = NovelManifest(
        novel_id="novel_1",
        title="示例",
        author=None,
        source_language="zh-CN",
        genre_candidates=["替嫁"],
        total_chapters=5,
        total_chars=5000,
        synopsis="一部用于测试的小说。",
        protagonist_candidates=["林晚"],
        source_warnings=[],
    )
    assert manifest.total_chapters == 5
    with pytest.raises(ValidationError):
        NovelManifest(
            novel_id="novel_1",
            title="示例",
            author=None,
            source_language="zh-CN",
            genre_candidates=["替嫁"],
            total_chapters=5,
            total_chars=5000,
            synopsis="一部用于测试的小说。",
            protagonist_candidates=["林晚"],
            source_warnings=[],
            unexpected="boom",
        )


def test_episode_card_literal_and_required_fields():
    card = EpisodeCard(
        episode_no=1,
        objective="翻盘",
        conflict="遭遇羞辱",
        new_information="发现线索",
        emotional_shift="从压抑到反击",
        payoff="公开打脸",
        cliffhanger="门外站着真正证人",
        clip_potential="high",
        paywall_candidate=True,
        source_refs=["chapter_1"],
    )
    assert card.clip_potential == "high"


def test_dialogue_line_accepts_optional_subtext():
    line = DialogueLine(speaker="林晚", text="我不认输。", subtext=None)
    assert line.speaker == "林晚"

