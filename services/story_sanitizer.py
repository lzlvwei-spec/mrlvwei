from __future__ import annotations

import re
from difflib import SequenceMatcher

from schemas.control import (
    CharacterBibleArtifact,
    CharacterBibleEntry,
    FullTextReadinessReport,
    GlobalStoryControl,
    PlotTimelineArtifact,
    PlotTimelineEntry,
    RevealPlanArtifact,
    RevealPlanEntry,
    SecretRevealEntry,
    StoryMapBeat,
    StorySanitizerInput,
    StorySanitizerOutput,
)


PLANNING_KEYWORDS = [
    "退婚",
    "下山",
    "续命",
    "闪婚",
    "契约",
    "婚约",
    "财阀",
    "豪门",
    "病危",
    "护短",
    "打脸",
    "反击",
    "翻盘",
    "掉马",
    "身份",
    "秘密",
    "真相",
    "危机",
    "证据",
    "站队",
    "调查",
    "联手",
    "公开",
    "婚礼",
    "生死",
    "陷害",
    "玄学",
]

NOISY_NAME_TOKENS = {
    "云雾缭绕",
    "山的地界",
    "叶家的办",
    "华严洞内",
    "史上最诡",
    "车门打开",
    "不周山",
    "绝云峰顶",
}

IDENTITY_KEYWORDS = ("身份", "马甲", "真千金", "假千金", "亲生", "血脉", "继承", "财阀")
RELATIONSHIP_KEYWORDS = ("闪婚", "婚约", "契约", "偏爱", "护短", "同居", "夫妻", "联手", "站队")
REVERSAL_KEYWORDS = ("反杀", "翻盘", "打脸", "反转", "公开", "揭穿", "证据")


class StorySanitizerService:
    def sanitize(self, payload: StorySanitizerInput) -> StorySanitizerOutput:
        canonical_names = self._build_canonical_names(payload.character_bible.characters)
        sanitized_characters = self._sanitize_character_bible(
            payload.character_bible.characters,
            canonical_names,
        )
        canonical_names = [item.character_name for item in sanitized_characters]

        sanitized_story_control, cleaned_story_count = self._sanitize_story_control(
            payload.global_story_control,
            canonical_names,
        )
        sanitized_character_bible, cleaned_character_count = self._build_character_bible_artifact(
            payload.character_bible,
            sanitized_characters,
        )
        sanitized_plot_timeline, cleaned_timeline_count = self._sanitize_plot_timeline(
            payload.plot_timeline,
            canonical_names,
        )
        reveal_plan = self._build_reveal_plan(
            sanitized_story_control,
            canonical_names,
        )
        sanitized_story_control = sanitized_story_control.model_copy(
            update={
                "character_bible": sanitized_character_bible.characters,
                "must_keep_candidates": self._build_must_keep_candidates(
                    sanitized_story_control,
                    sanitized_plot_timeline,
                    reveal_plan,
                    canonical_names,
                ),
                "secret_reveal_table": self._sanitize_secret_reveal_table(
                    sanitized_story_control.secret_reveal_table,
                    canonical_names,
                ),
                "must_remember_rules": [
                    "后续节点优先读取 sanitized 控制文件，不要再把原文式长段落直接往下传。",
                    "人物、事件、秘密和冲突都按策划级短句使用，保留 source_refs 作为追溯证据。",
                    *sanitized_story_control.must_remember_rules[:2],
                ],
            }
        )
        residual_issues = self._build_residual_issues(
            sanitized_story_control=sanitized_story_control,
            sanitized_character_bible=sanitized_character_bible,
            sanitized_plot_timeline=sanitized_plot_timeline,
            readiness_report=payload.full_text_readiness_report,
        )
        cleaned_text_count = cleaned_story_count + cleaned_character_count + cleaned_timeline_count
        sanitizer_gate_passed = payload.full_text_readiness_report.gate_passed and not residual_issues

        return StorySanitizerOutput(
            sanitized_story_control=sanitized_story_control,
            sanitized_character_bible=sanitized_character_bible,
            sanitized_plot_timeline=sanitized_plot_timeline,
            reveal_plan=reveal_plan,
            cleaned_text_count=cleaned_text_count,
            sanitizer_gate_passed=sanitizer_gate_passed,
            residual_issues=residual_issues,
            rule_trace=[
                "generation_mode=heuristic",
                f"cleaned_text_count={cleaned_text_count}",
                f"sanitized_story_map_count={len(sanitized_story_control.global_story_map)}",
                f"sanitized_character_count={sanitized_character_bible.total_characters}",
                f"sanitized_timeline_event_count={sanitized_plot_timeline.total_events}",
                f"reveal_plan_count={reveal_plan.total_reveals}",
                f"sanitizer_gate_passed={sanitizer_gate_passed}",
            ],
        )

    def _sanitize_story_control(
        self,
        global_story_control: GlobalStoryControl,
        canonical_names: list[str],
    ) -> tuple[GlobalStoryControl, int]:
        cleaned_count = 0
        sanitized_overview, changed = self._compress_overview(global_story_control.overview, canonical_names)
        cleaned_count += int(changed)

        sanitized_conflicts: list[str] = []
        for item in global_story_control.main_conflicts:
            compressed, changed = self._compress_conflict(item, canonical_names)
            cleaned_count += int(changed)
            if compressed and compressed not in sanitized_conflicts:
                sanitized_conflicts.append(compressed)

        sanitized_story_map: list[StoryMapBeat] = []
        for beat in global_story_control.global_story_map:
            sanitized_label, label_changed = self._compress_planning_label(
                beat.label or beat.summary,
                canonical_names,
                beat.beat_type,
            )
            sanitized_summary, summary_changed = self._compress_summary(
                beat.summary or beat.label,
                canonical_names,
                beat.beat_type,
                sanitized_label,
            )
            cleaned_count += int(label_changed) + int(summary_changed)
            sanitized_story_map.append(
                StoryMapBeat(
                    beat_id=beat.beat_id,
                    label=sanitized_label,
                    stage=beat.stage,
                    beat_type=beat.beat_type,
                    summary=sanitized_summary,
                    function_in_pipeline=self._compress_pipeline_function(beat.beat_type, beat.stage),
                    linked_characters=self._sanitize_character_refs(beat.linked_characters, canonical_names),
                    recommended_episode_window=beat.recommended_episode_window,
                    chapter_refs=list(beat.chapter_refs),
                    source_refs=list(beat.source_refs),
                )
            )

        sanitized_secret_reveal_table = self._sanitize_secret_reveal_table(
            global_story_control.secret_reveal_table,
            canonical_names,
        )
        cleaned_count += len(global_story_control.secret_reveal_table)

        sanitized = GlobalStoryControl(
            novel_id=global_story_control.novel_id,
            title=global_story_control.title,
            control_stage="sanitized",
            overview=sanitized_overview,
            main_conflicts=sanitized_conflicts[:6],
            must_keep_candidates=[],
            global_story_map=sanitized_story_map,
            character_bible=list(global_story_control.character_bible),
            secret_reveal_table=sanitized_secret_reveal_table,
            must_remember_rules=list(global_story_control.must_remember_rules),
            chapter_chunk_ids=list(global_story_control.chapter_chunk_ids),
            total_chapters=global_story_control.total_chapters,
            covered_chapter_count=global_story_control.covered_chapter_count,
            covered_chapter_range=global_story_control.covered_chapter_range,
            total_chunks=global_story_control.total_chunks,
            covered_chunk_count=global_story_control.covered_chunk_count,
            full_text_coverage_complete=global_story_control.full_text_coverage_complete,
            global_merge_stable=global_story_control.global_merge_stable,
            source_refs=list(global_story_control.source_refs),
            uncertainty_notes=list(global_story_control.uncertainty_notes),
        )
        return sanitized, cleaned_count

    def _build_character_bible_artifact(
        self,
        artifact: CharacterBibleArtifact,
        characters: list[CharacterBibleEntry],
    ) -> tuple[CharacterBibleArtifact, int]:
        return (
            CharacterBibleArtifact(
                novel_id=artifact.novel_id,
                title=artifact.title,
                full_text_coverage_complete=artifact.full_text_coverage_complete,
                global_merge_stable=artifact.global_merge_stable,
                covered_chapter_range=artifact.covered_chapter_range,
                total_characters=len(characters),
                characters=characters,
            ),
            len(characters),
        )

    def _sanitize_character_bible(
        self,
        characters: list[CharacterBibleEntry],
        canonical_names: list[str],
    ) -> list[CharacterBibleEntry]:
        sanitized: list[CharacterBibleEntry] = []
        seen_names: set[str] = set()
        for entry in characters:
            standardized_name = self._canonicalize_name(entry.character_name, canonical_names)
            if not self._looks_like_character_name(standardized_name):
                continue
            if standardized_name in seen_names:
                continue
            seen_names.add(standardized_name)
            sanitized_axes = self._sanitize_relationship_axes(entry.relationship_axes, standardized_name, canonical_names)
            sanitized.append(
                CharacterBibleEntry(
                    character_name=standardized_name,
                    role_type=entry.role_type,
                    public_identity=self._short_text(entry.public_identity, 18, standardized_name),
                    hidden_identity=self._short_text(entry.hidden_identity, 18) if entry.hidden_identity else None,
                    core_desire=self._short_text(entry.core_desire, 18, "完成核心目标"),
                    core_wound=self._short_text(entry.core_wound, 18) if entry.core_wound else None,
                    stable_traits=self._sanitize_short_list(entry.stable_traits, 4, 8),
                    relationship_axes=sanitized_axes[:4],
                    do_not_break_rules=self._sanitize_short_list(entry.do_not_break_rules, 4, 20),
                    source_refs=list(entry.source_refs),
                )
            )
        return sanitized

    def _sanitize_plot_timeline(
        self,
        artifact: PlotTimelineArtifact,
        canonical_names: list[str],
    ) -> tuple[PlotTimelineArtifact, int]:
        sanitized_entries: list[PlotTimelineEntry] = []
        cleaned_count = 0
        for entry in artifact.timeline:
            clean_title, title_changed = self._compress_timeline_title(
                entry.title or entry.summary,
                canonical_names,
                entry.event_type,
            )
            clean_summary, summary_changed = self._compress_summary(
                entry.summary or entry.title,
                canonical_names,
                entry.event_type,
                clean_title,
            )
            cleaned_count += int(title_changed) + int(summary_changed)
            sanitized_entries.append(
                PlotTimelineEntry(
                    sequence_no=entry.sequence_no,
                    title=clean_title,
                    event_type=entry.event_type,
                    summary=clean_summary,
                    actors=self._sanitize_character_refs(entry.actors, canonical_names),
                    chapter_refs=list(entry.chapter_refs),
                    source_refs=list(entry.source_refs),
                )
            )
        return (
            PlotTimelineArtifact(
                novel_id=artifact.novel_id,
                title=artifact.title,
                full_text_coverage_complete=artifact.full_text_coverage_complete,
                global_merge_stable=artifact.global_merge_stable,
                covered_chapter_range=artifact.covered_chapter_range,
                total_events=len(sanitized_entries),
                timeline=sanitized_entries,
            ),
            cleaned_count,
        )

    def _sanitize_secret_reveal_table(
        self,
        secrets: list[SecretRevealEntry],
        canonical_names: list[str],
    ) -> list[SecretRevealEntry]:
        sanitized: list[SecretRevealEntry] = []
        for item in secrets:
            summary, _ = self._compress_summary(
                item.secret_summary,
                canonical_names,
                "secret",
                "秘密揭露",
            )
            trigger_hint = self._short_text(item.trigger_hint, 26, "下一步触发揭露")
            sanitized.append(
                SecretRevealEntry(
                    secret_id=item.secret_id,
                    secret_summary=summary,
                    current_holders=self._sanitize_character_refs(item.current_holders, canonical_names),
                    hidden_from=self._sanitize_character_refs(item.hidden_from, canonical_names),
                    reveal_priority=item.reveal_priority,
                    reveal_window_hint=item.reveal_window_hint,
                    trigger_hint=trigger_hint,
                    chapter_refs=list(item.chapter_refs),
                    source_refs=list(item.source_refs),
                )
            )
        return sanitized

    def _build_reveal_plan(
        self,
        story_control: GlobalStoryControl,
        canonical_names: list[str],
    ) -> RevealPlanArtifact:
        reveals: list[RevealPlanEntry] = []
        for index, item in enumerate(story_control.secret_reveal_table, start=1):
            reveal_type = self._resolve_reveal_type(item.secret_summary)
            reveal_label = self._short_text(item.secret_summary, 18, "关键揭露")
            reveals.append(
                RevealPlanEntry(
                    reveal_id=f"reveal_{index:02d}",
                    reveal_type=reveal_type,
                    reveal_label=reveal_label,
                    reveal_summary=self._short_text(item.secret_summary, 32, reveal_label),
                    reveal_priority=item.reveal_priority,
                    stage_hint=item.reveal_window_hint,
                    trigger_hint=self._short_text(item.trigger_hint, 24, "作为后续翻盘触发点"),
                    payoff_goal=self._resolve_payoff_goal(item.secret_summary),
                    chapter_refs=list(item.chapter_refs),
                    source_refs=list(item.source_refs),
                )
            )
        return RevealPlanArtifact(
            novel_id=story_control.novel_id,
            title=story_control.title,
            total_reveals=len(reveals),
            reveals=reveals,
        )

    def _build_must_keep_candidates(
        self,
        story_control: GlobalStoryControl,
        plot_timeline: PlotTimelineArtifact,
        reveal_plan: RevealPlanArtifact,
        canonical_names: list[str],
    ) -> list[str]:
        candidates = [
            *story_control.main_conflicts[:3],
            *[item.label for item in story_control.global_story_map if item.beat_type in {"mainline", "relationship", "payoff"}][:4],
            *[item.title for item in plot_timeline.timeline[:3]],
            *[item.reveal_label for item in reveal_plan.reveals[:3]],
        ]
        deduped: list[str] = []
        for item in candidates:
            cleaned = self._short_text(item, 22)
            if not self._is_planning_grade_candidate(cleaned, canonical_names):
                continue
            if cleaned and cleaned not in deduped:
                deduped.append(cleaned)
        return deduped[:8]

    def _build_residual_issues(
        self,
        *,
        sanitized_story_control: GlobalStoryControl,
        sanitized_character_bible: CharacterBibleArtifact,
        sanitized_plot_timeline: PlotTimelineArtifact,
        readiness_report: FullTextReadinessReport,
    ) -> list[str]:
        issues: list[str] = []
        long_story_nodes = [
            beat.label
            for beat in sanitized_story_control.global_story_map
            if self._looks_like_raw_excerpt(beat.label) or len(beat.label) > 26
        ]
        if long_story_nodes:
            issues.append("部分 story_map 节点仍然偏长，尚未完全压到策划级短句。")
        noisy_axes = [
            axis
            for item in sanitized_character_bible.characters
            for axis in item.relationship_axes
            if "与" not in axis or "：" not in axis
        ]
        if noisy_axes:
            issues.append("部分人物关系轴仍不够标准化。")
        long_titles = [
            item.title
            for item in sanitized_plot_timeline.timeline
            if self._looks_like_raw_excerpt(item.title) or len(item.title) > 24
        ]
        if long_titles:
            issues.append("部分时间线标题仍残留原文式长句。")
        if not readiness_report.gate_passed:
            issues.append("全文理解门槛本身未通过，策划级清洗结果不能视为正式生产输入。")
        return issues

    def _build_canonical_names(self, characters: list[CharacterBibleEntry]) -> list[str]:
        names: list[str] = []
        for entry in characters:
            cleaned = self._clean_name(entry.character_name)
            if self._looks_like_character_name(cleaned) and cleaned not in names:
                names.append(cleaned)
        return names

    def _clean_name(self, value: str | None) -> str:
        text = self._normalize_text(value)
        text = re.sub(r"[“”\"'《》〈〉【】\[\]()（）<>]", "", text)
        text = re.sub(r"(先生|小姐|女士|少爷|夫人|总裁|大师|真人|医生)$", "", text)
        text = text.removesuffix("的")
        return text

    def _canonicalize_name(self, name: str, canonical_names: list[str]) -> str:
        cleaned = self._clean_name(name)
        if not cleaned:
            return ""
        if cleaned in canonical_names:
            return cleaned
        for candidate in canonical_names:
            if cleaned in candidate or candidate in cleaned:
                return candidate
        best_match = cleaned
        best_ratio = 0.0
        for candidate in canonical_names:
            ratio = SequenceMatcher(None, cleaned, candidate).ratio()
            if ratio > best_ratio:
                best_ratio = ratio
                best_match = candidate
        if best_ratio >= 0.6:
            return best_match
        return cleaned

    def _sanitize_character_refs(self, names: list[str], canonical_names: list[str]) -> list[str]:
        sanitized: list[str] = []
        for name in names:
            canonical = self._canonicalize_name(name, canonical_names)
            if not self._looks_like_character_name(canonical):
                continue
            if canonical not in sanitized:
                sanitized.append(canonical)
        return sanitized

    def _sanitize_relationship_axes(
        self,
        axes: list[str],
        self_name: str,
        canonical_names: list[str],
    ) -> list[str]:
        sanitized: list[str] = []
        for axis in axes:
            text = self._normalize_text(axis)
            if not text:
                continue
            match = re.match(r"^与(.+?)：(.+)$", text)
            if match is None:
                continue
            counterpart = self._canonicalize_name(match.group(1), canonical_names)
            relation = self._short_text(match.group(2), 10, "关系拉扯")
            if counterpart == self_name or not self._looks_like_character_name(counterpart):
                continue
            if counterpart in NOISY_NAME_TOKENS:
                continue
            formatted = f"与{counterpart}：{relation}"
            if formatted not in sanitized:
                sanitized.append(formatted)
        return sanitized

    def _compress_overview(self, text: str, canonical_names: list[str]) -> tuple[str, bool]:
        cleaned = self._normalize_text(text)
        if "简介：" in cleaned:
            cleaned = cleaned.split("简介：", 1)[1]
        sentences = self._split_sentences(cleaned)
        focused = [item for item in sentences if self._contains_name_or_keyword(item, canonical_names)]
        source = focused or sentences
        compressed = " ".join(source[:2]).strip()
        compressed = self._short_text(compressed, 96, cleaned[:48] if cleaned else "全书概述待补")
        return compressed, compressed != text

    def _compress_conflict(self, text: str, canonical_names: list[str]) -> tuple[str, bool]:
        cleaned = self._normalize_text(text)
        names = self._extract_present_names(cleaned, canonical_names)
        keywords = self._extract_keywords(cleaned)
        if names or keywords:
            head = "、".join(names[:2]) if names else "主角线"
            tail = "、".join(keywords[:2]) if keywords else self._pick_short_clause(cleaned, 10)
            compressed = self._short_text(f"{head}围绕{tail}爆发冲突", 22, tail or "核心冲突升级")
        elif self._looks_like_raw_excerpt(cleaned):
            compressed = "核心冲突升级"
        else:
            compressed = self._short_text(self._pick_short_clause(cleaned, 16), 22, "核心冲突升级")
        return compressed, compressed != text

    def _compress_planning_label(
        self,
        text: str,
        canonical_names: list[str],
        beat_type: str,
    ) -> tuple[str, bool]:
        cleaned = self._normalize_text(text)
        names = self._extract_present_names(cleaned, canonical_names)
        keywords = self._extract_keywords(cleaned)
        fallback_prefix = {
            "mainline": "主线推进",
            "relationship": "关系升级",
            "secret": "秘密抛出",
            "payoff": "爽点兑现",
            "sideline": "支线补充",
        }.get(beat_type, "剧情推进")
        if names or keywords:
            parts = []
            if names:
                parts.append("、".join(names[:2]))
            if keywords:
                parts.append("、".join(keywords[:2]))
            compressed = self._short_text("".join(parts), 18, fallback_prefix)
        elif self._looks_like_raw_excerpt(cleaned):
            compressed = fallback_prefix
        else:
            compressed = self._short_text(self._pick_short_clause(cleaned, 14), 18, fallback_prefix)
        return compressed, compressed != text

    def _compress_timeline_title(
        self,
        text: str,
        canonical_names: list[str],
        event_type: str,
    ) -> tuple[str, bool]:
        cleaned = self._normalize_text(text)
        names = self._extract_present_names(cleaned, canonical_names)
        keywords = self._extract_keywords(cleaned)
        suffix = {
            "relationship": "关系推进",
            "conflict": "冲突升级",
            "identity": "身份揭露",
            "reversal": "翻盘节点",
        }.get(event_type, "事件推进")
        if names or keywords:
            left = "、".join(names[:2]) if names else ""
            right = "、".join(keywords[:2]) if keywords else suffix
            compressed = self._short_text(f"{left}{right}", 20, suffix)
        elif self._looks_like_raw_excerpt(cleaned):
            compressed = suffix
        else:
            compressed = self._short_text(self._pick_short_clause(cleaned, 14), 20, suffix)
        return compressed, compressed != text

    def _compress_summary(
        self,
        text: str,
        canonical_names: list[str],
        summary_type: str,
        fallback_label: str,
    ) -> tuple[str, bool]:
        cleaned = self._normalize_text(text)
        sentences = self._split_sentences(cleaned)
        focused = [item for item in sentences if self._contains_name_or_keyword(item, canonical_names)]
        source = focused or sentences
        base = source[0] if source else cleaned
        compressed = self._short_text(base, 40, fallback_label)
        if compressed == fallback_label and len(source) > 1:
            compressed = self._short_text(source[1], 40, fallback_label)
        if self._looks_like_raw_excerpt(compressed):
            names = self._extract_present_names(cleaned, canonical_names)
            keywords = self._extract_keywords(cleaned)
            summary_prefix = {
                "secret": "关键秘密开始浮出",
                "relationship": "关系变化被迫升级",
                "payoff": "爽点在本段集中兑现",
            }.get(summary_type, "本段主线继续推进")
            synthesized = summary_prefix
            if names:
                synthesized = f"{'、'.join(names[:2])}围绕{summary_prefix}"
            if keywords:
                synthesized = f"{synthesized}，重点落在{'、'.join(keywords[:2])}"
            compressed = self._short_text(synthesized, 40, fallback_label)
        return compressed, compressed != text

    def _compress_pipeline_function(self, beat_type: str, stage: str) -> str:
        if beat_type == "relationship":
            return f"在{stage}阶段推进核心关系与站队变化。"
        if beat_type == "secret":
            return f"在{stage}阶段抛出秘密并为揭露预留窗口。"
        if beat_type == "payoff":
            return f"在{stage}阶段兑现爽点并制造追看动力。"
        if beat_type == "sideline":
            return f"在{stage}阶段补充支线信息，但不抢主线。"
        return f"在{stage}阶段稳定推进主线因果。"

    def _resolve_reveal_type(self, text: str) -> str:
        if any(keyword in text for keyword in IDENTITY_KEYWORDS):
            return "identity"
        if any(keyword in text for keyword in RELATIONSHIP_KEYWORDS):
            return "relationship"
        if any(keyword in text for keyword in REVERSAL_KEYWORDS):
            return "reversal"
        return "secret"

    def _resolve_payoff_goal(self, text: str) -> str:
        reveal_type = self._resolve_reveal_type(text)
        if reveal_type == "identity":
            return "用于掉马、身份翻面和收费点推进。"
        if reveal_type == "relationship":
            return "用于护短兑现、站队升级和关系付费点。"
        if reveal_type == "reversal":
            return "用于翻盘、打脸和公开反杀。"
        return "用于秘密揭露、追看钩子和中段反转。"

    def _extract_present_names(self, text: str, canonical_names: list[str]) -> list[str]:
        names: list[str] = []
        for name in canonical_names:
            if name and name in text and name not in names:
                names.append(name)
        return names

    def _extract_keywords(self, text: str) -> list[str]:
        found: list[str] = []
        for keyword in PLANNING_KEYWORDS:
            if keyword in text and keyword not in found:
                found.append(keyword)
        return found

    def _split_sentences(self, text: str) -> list[str]:
        if not text:
            return []
        parts = re.split(r"[。！？；!?\n]+", text)
        return [self._normalize_text(item) for item in parts if self._normalize_text(item)]

    def _pick_short_clause(self, text: str, max_chars: int) -> str:
        for sentence in self._split_sentences(text):
            if 4 <= len(sentence) <= max_chars:
                return sentence
        return self._short_text(text, max_chars)

    def _contains_name_or_keyword(self, text: str, canonical_names: list[str]) -> bool:
        return bool(self._extract_present_names(text, canonical_names) or self._extract_keywords(text))

    def _looks_like_character_name(self, value: str) -> bool:
        if not value:
            return False
        if value in NOISY_NAME_TOKENS:
            return False
        if len(value) < 2 or len(value) > 8:
            return False
        if any(char in value for char in " ，。！？：；、/|-_0123456789"):
            return False
        if re.search(r"(云雾|地界|病房|古松|低飞|权威|平静|画|森林|边缘|专家|小姐|大师)$", value):
            return False
        return True

    def _looks_like_raw_excerpt(self, text: str | None) -> bool:
        if not text:
            return False
        normalized = self._normalize_text(text)
        return (
            len(normalized) > 48
            or "《第" in normalized
            or normalized.count("，") >= 4
            or normalized.count(" ") >= 6
        )

    def _sanitize_short_list(self, items: list[str], limit: int, max_chars: int) -> list[str]:
        sanitized: list[str] = []
        for item in items:
            cleaned = self._short_text(item, max_chars)
            if cleaned and cleaned not in sanitized:
                sanitized.append(cleaned)
        return sanitized[:limit]

    def _is_planning_grade_candidate(self, text: str, canonical_names: list[str]) -> bool:
        cleaned = self._normalize_text(text)
        if not cleaned:
            return False
        if cleaned in NOISY_NAME_TOKENS or self._looks_like_character_name(cleaned):
            return False
        keywords = self._extract_keywords(cleaned)
        names = self._extract_present_names(cleaned, canonical_names)
        relation_markers = ("关系", "秘密", "揭露", "翻盘", "打脸", "续命", "闪婚", "婚约", "财阀", "豪门", "病危", "护短", "站队")
        if keywords:
            return True
        if len(names) >= 2:
            return True
        return any(marker in cleaned for marker in relation_markers)

    def _short_text(self, text: str | None, max_chars: int, fallback: str = "") -> str:
        cleaned = self._normalize_text(text)
        if not cleaned:
            return fallback
        if len(cleaned) <= max_chars:
            return cleaned
        truncated = cleaned[: max_chars - 1].rstrip("，。！？；、 ")
        return f"{truncated}…"

    def _normalize_text(self, text: str | None) -> str:
        if text is None:
            return ""
        normalized = str(text).replace("\u3000", " ")
        normalized = re.sub(r"\s+", " ", normalized)
        return normalized.strip(" \n\r\t")
