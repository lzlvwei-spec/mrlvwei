from __future__ import annotations

from services.parsing import detect_genres, extract_character_candidates, read_source_text, split_into_chapters


def test_split_sample_novel_into_chapters(sample_file_path):
    text = read_source_text(sample_file_path)
    chapters = split_into_chapters(text)
    assert len(chapters) == 5
    assert chapters[0].title
    assert "替嫁" in chapters[0].title


def test_detect_genres_finds_short_drama_signals(sample_file_path):
    text = read_source_text(sample_file_path)
    genres = detect_genres(text)
    assert "替嫁" in genres
    assert any("豪门" in genre or genre == "替嫁" for genre in genres)


def test_extract_character_candidates_filters_dirty_tokens():
    text = "叶谨诚的手顿住了。时烟烟看着叶谨诚，轻声笑了。叶总没说话。就在这时，守拙真人来了。然后时烟烟的手机响了。"
    names = extract_character_candidates(text, top_k=6)

    assert "叶谨诚" in names
    assert "时烟烟" in names
    assert "守拙真人" in names
    assert "叶谨诚的" not in names
    assert "时烟烟的" not in names
    assert "叶总" not in names
    assert "然后" not in names
