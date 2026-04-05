from __future__ import annotations

from math import ceil

from schemas.control import (
    BatchContinuitySummary,
    CharacterBibleArtifact,
    CharacterBibleEntry,
    ChapterChunkIndex,
    ChapterChunkRef,
    ChapterEvidenceItem,
    ChunkExtractionBundle,
    ChunkExtractionOutput,
    FullTextReadinessReport,
    GlobalStoryControl,
    PlotTimelineArtifact,
    PlotTimelineEntry,
    ScriptBatchContext,
    SecretRevealEntry,
    StoryMapBeat,
)
from schemas.ip import IPDecompositionOutput, StoryEvent
from schemas.novel import Chapter, ChapterList, NovelManifest
from services.chunking import chunk_chapters
from services.parsing import extract_character_candidates


class StoryControlService:
    def build_initial_global_control(
        self,
        *,
        manifest: NovelManifest,
        chapter_list: ChapterList,
    ) -> GlobalStoryControl:
        sampled_chapters = self._sample_chapters(chapter_list.chapters, max_items=8)
        story_map = [
            StoryMapBeat(
                beat_id=f"init_beat_{chapter.chapter_no:03d}",
                label=f"第{chapter.chapter_no}章阶段锚点",
                stage=self._resolve_story_stage(
                    index=index - 1,
                    total=max(1, len(sampled_chapters)),
                ),
                beat_type="mainline" if index <= 3 else "sideline",
                summary=chapter.summary,
                function_in_pipeline="作为全书初始控制锚点，后续由章节块抽取和全局归并继续校准。",
                linked_characters=extract_character_candidates(
                    f"{chapter.title}\n{chapter.summary}\n{chapter.content[:1200]}",
                    top_k=4,
                ),
                recommended_episode_window=self._build_episode_window_hint(
                    index=index - 1,
                    total=max(1, len(sampled_chapters)),
                ),
                chapter_refs=[chapter.chapter_id],
                source_refs=chapter.source_refs or [chapter.chapter_id],
            )
            for index, chapter in enumerate(sampled_chapters, start=1)
        ]
        return GlobalStoryControl(
            novel_id=manifest.novel_id,
            title=manifest.title,
            control_stage="initial",
            overview=manifest.synopsis,
            main_conflicts=self._build_initial_conflicts(chapter_list.chapters),
            global_story_map=story_map,
            character_bible=[],
            secret_reveal_table=[],
            must_remember_rules=[
                "所有下游节点优先读取全局控制文件，而不是重新吞整本原文。",
                "章节块抽取只负责补证据、补关系变化、补秘密更新，再统一回写全局。",
                "局部写作必须同时服从全局故事地图、人物圣经和连续性摘要。",
            ],
            chapter_chunk_ids=[],
            total_chapters=len(chapter_list.chapters),
            covered_chapter_count=len(chapter_list.chapters),
            covered_chapter_range=self._chapter_range_from_chapters(chapter_list.chapters),
            total_chunks=0,
            covered_chunk_count=0,
            full_text_coverage_complete=False,
            global_merge_stable=False,
            source_refs=self._collect_source_refs_from_chapters(chapter_list.chapters[:8]),
            uncertainty_notes=[
                "当前只是初始全局控制文件，人物圣经、秘密揭露表和剧情时间线要等待章节块归并完成后再定稿。"
            ],
        )

    def build_chapter_chunk_index(
        self,
        chapter_list: ChapterList,
        *,
        max_chars: int = 4000,
    ) -> ChapterChunkIndex:
        grouped = chunk_chapters(chapter_list.chapters, max_chars=max_chars)
        chunks = [
            ChapterChunkRef(
                chunk_id=f"chunk_{index:02d}",
                chunk_label=f"章节块 {index}",
                start_chapter_no=group[0].chapter_no,
                end_chapter_no=group[-1].chapter_no,
                chapter_ids=[chapter.chapter_id for chapter in group],
                chapter_refs=[chapter.chapter_id for chapter in group],
                summary=" / ".join(chapter.summary for chapter in group[:3]),
            )
            for index, group in enumerate(grouped, start=1)
        ]
        return ChapterChunkIndex(chunks=chunks)

    def extract_chunk_updates(
        self,
        *,
        chunk_index: ChapterChunkIndex,
        chapter_list: ChapterList,
        ip_output: IPDecompositionOutput,
    ) -> ChunkExtractionBundle:
        chapter_map = {chapter.chapter_id: chapter for chapter in chapter_list.chapters}
        event_map = self._events_by_chapter(ip_output)
        hook_map = self._hook_expectation_by_chapter(ip_output)
        payoff_map = self._payoff_by_chapter(ip_output)
        extraction_outputs: list[ChunkExtractionOutput] = []
        seen_characters: set[str] = set()

        for chunk in chunk_index.chunks:
            chunk_chapters = [chapter_map[chapter_id] for chapter_id in chunk.chapter_ids if chapter_id in chapter_map]
            chunk_events = [
                event
                for chapter_id in chunk.chapter_ids
                for event in event_map.get(chapter_id, [])
            ]
            chunk_major_characters = self._build_chunk_major_characters(chunk_chapters, chunk_events)
            new_characters = [name for name in chunk_major_characters if name not in seen_characters]
            seen_characters.update(chunk_major_characters)
            relationship_updates = self._build_relationship_updates(chunk_events, ip_output)
            secret_updates = self._build_secret_updates(chunk.chapter_ids, chunk_events, hook_map)
            payoff_updates = self._build_payoff_updates(chunk.chapter_ids, chunk_events, payoff_map)
            evidence_items = self._build_chunk_evidence_items(chunk, chunk_chapters, chunk_events)

            extraction_outputs.append(
                ChunkExtractionOutput(
                    chunk_id=chunk.chunk_id,
                    chunk_label=chunk.chunk_label,
                    start_chapter_no=chunk.start_chapter_no,
                    end_chapter_no=chunk.end_chapter_no,
                    chapter_refs=list(chunk.chapter_refs),
                    major_characters=chunk_major_characters,
                    new_characters=new_characters,
                    key_events=self._build_chunk_key_events(chunk_events, chunk_chapters),
                    relationship_changes=relationship_updates[:6],
                    evidence_chapters=list(chunk.chapter_ids),
                    confidence=self._build_chunk_confidence(
                        chunk_major_characters=chunk_major_characters,
                        chunk_events=chunk_events,
                        chapter_count=len(chunk_chapters),
                    ),
                    scope_summary=" / ".join(chapter.summary for chapter in chunk_chapters[:3]),
                    story_beats=self._build_chunk_story_beats(chunk_events, chunk_chapters),
                    relationship_updates=relationship_updates,
                    secret_updates=secret_updates,
                    payoff_updates=payoff_updates,
                    carry_forward_questions=self._build_carry_forward_questions(chunk_events, chunk_chapters),
                    evidence_items=evidence_items,
                )
            )

        return ChunkExtractionBundle(extractions=extraction_outputs)

    def merge_global_control(
        self,
        *,
        initial_control: GlobalStoryControl,
        manifest: NovelManifest,
        ip_output: IPDecompositionOutput,
        chunk_index: ChapterChunkIndex,
        chunk_bundle: ChunkExtractionBundle,
        effective_episode_count: int,
    ) -> GlobalStoryControl:
        story_map = self._build_story_map(
            ip_output=ip_output,
            chunk_bundle=chunk_bundle,
            effective_episode_count=effective_episode_count,
        )
        character_bible = self._build_character_bible(ip_output)
        secret_reveal_table = self._build_secret_reveal_table(
            ip_output=ip_output,
            chunk_bundle=chunk_bundle,
            effective_episode_count=effective_episode_count,
        )
        covered_chapter_ids = self._dedupe(
            [chapter_ref for extraction in chunk_bundle.extractions for chapter_ref in extraction.chapter_refs]
        )
        full_text_coverage_complete = (
            ip_output.full_text_coverage_complete
            and len(chunk_bundle.extractions) == len(chunk_index.chunks)
            and len(covered_chapter_ids) == manifest.total_chapters
        )
        global_merge_stable = (
            full_text_coverage_complete
            and ip_output.global_merge_stable
            and len(character_bible) >= 2
            and len(story_map) >= max(1, min(4, len(chunk_bundle.extractions)))
            and len(ip_output.event_table.events) >= max(3, min(12, max(1, manifest.total_chapters // 4)))
        )
        source_refs = self._dedupe(
            [
                *initial_control.source_refs,
                *[ref for beat in story_map for ref in beat.source_refs],
                *[ref for item in character_bible for ref in item.source_refs],
                *[ref for item in secret_reveal_table for ref in item.source_refs],
            ]
        )
        covered_range = self._chapter_range_from_chunks(chunk_index.chunks)

        return GlobalStoryControl(
            novel_id=manifest.novel_id,
            title=manifest.title,
            control_stage="merged",
            overview=manifest.synopsis,
            main_conflicts=self._build_merged_conflicts(ip_output, chunk_bundle),
            global_story_map=story_map,
            character_bible=character_bible,
            secret_reveal_table=secret_reveal_table,
            must_remember_rules=[
                "改编策划、分集规划、剧本写作优先读取全局故事地图，而不是重新理解全文。",
                "人物圣经用于锁定人设、关系轴和不可破坏的动机约束。",
                "秘密揭露表用于控制掉马、反转、集尾悬念和付费节点的节奏。",
                "局部写作只读取当前批次证据和连续性摘要，不允许脱离全局主线。",
            ],
            chapter_chunk_ids=[chunk.chunk_id for chunk in chunk_index.chunks],
            total_chapters=manifest.total_chapters,
            covered_chapter_count=len(covered_chapter_ids),
            covered_chapter_range=covered_range,
            total_chunks=len(chunk_index.chunks),
            covered_chunk_count=len(chunk_bundle.extractions),
            full_text_coverage_complete=full_text_coverage_complete,
            global_merge_stable=global_merge_stable,
            source_refs=source_refs,
            uncertainty_notes=self._build_uncertainty_notes(chunk_bundle, global_merge_stable),
        )

    def build_character_bible_artifact(
        self,
        *,
        global_control: GlobalStoryControl,
    ) -> CharacterBibleArtifact:
        return CharacterBibleArtifact(
            novel_id=global_control.novel_id,
            title=global_control.title,
            full_text_coverage_complete=global_control.full_text_coverage_complete,
            global_merge_stable=global_control.global_merge_stable,
            covered_chapter_range=global_control.covered_chapter_range,
            total_characters=len(global_control.character_bible),
            characters=global_control.character_bible,
        )

    def build_plot_timeline_artifact(
        self,
        *,
        manifest: NovelManifest,
        ip_output: IPDecompositionOutput,
        global_control: GlobalStoryControl,
    ) -> PlotTimelineArtifact:
        timeline = [
            PlotTimelineEntry(
                sequence_no=index,
                title=event.title,
                event_type=event.event_type,
                summary=event.summary,
                actors=list(event.actors),
                chapter_refs=list(event.chapter_refs),
                source_refs=list(event.chapter_refs),
            )
            for index, event in enumerate(ip_output.event_table.events, start=1)
        ]
        return PlotTimelineArtifact(
            novel_id=manifest.novel_id,
            title=manifest.title,
            full_text_coverage_complete=global_control.full_text_coverage_complete,
            global_merge_stable=global_control.global_merge_stable,
            covered_chapter_range=global_control.covered_chapter_range,
            total_events=len(timeline),
            timeline=timeline,
        )

    def build_full_text_readiness_report(
        self,
        *,
        manifest: NovelManifest,
        ip_output: IPDecompositionOutput,
        chunk_index: ChapterChunkIndex,
        chunk_bundle: ChunkExtractionBundle,
        global_control: GlobalStoryControl,
    ) -> FullTextReadinessReport:
        expected_chunk_ids = [chunk.chunk_id for chunk in chunk_index.chunks]
        extracted_chunk_ids = [extraction.chunk_id for extraction in chunk_bundle.extractions]
        missing_chunk_ids = [chunk_id for chunk_id in expected_chunk_ids if chunk_id not in extracted_chunk_ids]

        covered_chapter_ids = self._dedupe(
            [chapter_ref for extraction in chunk_bundle.extractions for chapter_ref in extraction.chapter_refs]
        )
        all_chapter_ids = self._dedupe(
            [chapter_id for chunk in chunk_index.chunks for chapter_id in chunk.chapter_ids]
        )
        uncovered_chapter_ids = [chapter_id for chapter_id in all_chapter_ids if chapter_id not in covered_chapter_ids]
        low_confidence_chunk_ids = [
            extraction.chunk_id
            for extraction in chunk_bundle.extractions
            if extraction.confidence < 0.55
        ]
        high_value_event_count = len(
            [
                event
                for event in ip_output.event_table.events
                if event.conflict_value >= 6 or event.payoff_value >= 7 or event.hook_candidate
            ]
        )
        major_character_count = len(global_control.character_bible)

        gate_issues: list[str] = []
        if not ip_output.full_text_coverage_complete:
            gate_issues.append("全文章节覆盖未完成")
        if missing_chunk_ids:
            gate_issues.append(f"仍有章节块未抽取：{'、'.join(missing_chunk_ids[:8])}")
        if uncovered_chapter_ids:
            gate_issues.append(f"仍有章节未进入抽取结果：{'、'.join(uncovered_chapter_ids[:8])}")
        if not global_control.full_text_coverage_complete:
            gate_issues.append("全局控制文件未确认全文覆盖完成")
        if not ip_output.global_merge_stable or not global_control.global_merge_stable:
            gate_issues.append("人物或主线事件归并仍不稳定")
        if major_character_count < 2:
            gate_issues.append("主要人物归并数量不足，暂不适合进入正式生产")
        if high_value_event_count < max(3, min(12, max(1, manifest.total_chapters // 4))):
            gate_issues.append("主线高价值事件数量不足，全文理解结果不稳定")
        if len(low_confidence_chunk_ids) > max(2, len(chunk_index.chunks) // 4):
            gate_issues.append("低置信度章节块过多，建议先补全文阅读质量")

        gate_passed = not gate_issues
        recommendation = (
            "允许进入 project_evaluator"
            if gate_passed
            else "先补全文理解链，不允许进入 project_evaluator"
        )
        return FullTextReadinessReport(
            novel_id=manifest.novel_id,
            title=manifest.title,
            total_chapters=manifest.total_chapters,
            covered_chapter_count=len(covered_chapter_ids),
            covered_chapter_range=global_control.covered_chapter_range or ip_output.covered_chapter_range,
            total_chunks=len(chunk_index.chunks),
            extracted_chunk_count=len(chunk_bundle.extractions),
            missing_chunk_ids=missing_chunk_ids,
            uncovered_chapter_ids=uncovered_chapter_ids,
            low_confidence_chunk_ids=low_confidence_chunk_ids,
            major_character_count=major_character_count,
            high_value_event_count=high_value_event_count,
            full_text_coverage_complete=(
                ip_output.full_text_coverage_complete and global_control.full_text_coverage_complete
            ),
            global_merge_stable=(
                ip_output.global_merge_stable and global_control.global_merge_stable
            ),
            gate_passed=gate_passed,
            gate_issues=gate_issues,
            recommendation=recommendation,
        )

    def build_script_batch_context(
        self,
        *,
        global_control: GlobalStoryControl,
        chunk_bundle: ChunkExtractionBundle,
        episode_start: int,
        episode_end: int,
        effective_episode_count: int,
        previous_batch_continuity: BatchContinuitySummary | None = None,
    ) -> ScriptBatchContext:
        previous_summary = previous_batch_continuity or BatchContinuitySummary(
            batch_id="batch_00",
            episode_range="0-0",
            continuity_summary="当前是首批写作，直接承接全局控制文件中的开局主线。",
            carry_forward_relationships=[],
            carry_forward_secrets=[],
            unresolved_threads=[],
            source_refs=[],
        )
        selected_evidence = self._select_batch_evidence(
            chunk_bundle=chunk_bundle,
            episode_start=episode_start,
            episode_end=episode_end,
            effective_episode_count=effective_episode_count,
        )
        selected_story_map = self._select_story_map_for_batch(
            global_control=global_control,
            episode_start=episode_start,
            episode_end=episode_end,
            effective_episode_count=effective_episode_count,
        )
        selected_secret_reveals = self._select_secrets_for_batch(
            global_control=global_control,
            episode_start=episode_start,
            episode_end=episode_end,
            effective_episode_count=effective_episode_count,
        )
        source_refs = self._dedupe([ref for item in selected_evidence for ref in item.source_refs])
        return ScriptBatchContext(
            batch_id=f"batch_{episode_start:02d}_{episode_end:02d}",
            episode_start=episode_start,
            episode_end=episode_end,
            global_story_map=selected_story_map,
            character_bible=global_control.character_bible,
            secret_reveal_table=selected_secret_reveals,
            previous_batch_continuity=previous_summary,
            current_batch_chapter_evidence=selected_evidence,
            current_batch_focus=[beat.label for beat in selected_story_map[:4]],
            source_refs=source_refs,
        )

    def _build_initial_conflicts(self, chapters: list[Chapter]) -> list[str]:
        if not chapters:
            return ["主冲突待补充。"]
        sampled = self._sample_chapters(chapters, max_items=4)
        return [chapter.summary for chapter in sampled]

    def _build_story_map(
        self,
        *,
        ip_output: IPDecompositionOutput,
        chunk_bundle: ChunkExtractionBundle,
        effective_episode_count: int,
    ) -> list[StoryMapBeat]:
        total = max(1, len(chunk_bundle.extractions))
        beats: list[StoryMapBeat] = []
        for index, extraction in enumerate(chunk_bundle.extractions, start=1):
            beat_type = self._resolve_chunk_beat_type(extraction)
            summary = extraction.scope_summary or " / ".join(extraction.key_events[:2]) or extraction.chunk_label
            beats.append(
                StoryMapBeat(
                    beat_id=f"global_beat_{index:02d}",
                    label=extraction.key_events[0] if extraction.key_events else extraction.chunk_label,
                    stage=self._resolve_story_stage(index - 1, total),
                    beat_type=beat_type,
                    summary=summary,
                    function_in_pipeline=self._build_pipeline_function(beat_type, index - 1, total),
                    linked_characters=extraction.major_characters[:5],
                    recommended_episode_window=self._build_episode_window_hint(
                        index=index - 1,
                        total=total,
                        effective_episode_count=effective_episode_count,
                    ),
                    chapter_refs=list(extraction.chapter_refs),
                    source_refs=list(extraction.chapter_refs),
                )
            )
        return beats or [
            StoryMapBeat(
                beat_id="global_beat_fallback",
                label="全书主线待补充",
                stage="开局绑定",
                beat_type="mainline",
                summary="当前还没有足够稳定的章节块归并结果。",
                function_in_pipeline="提示人工复核全书主线。",
                linked_characters=[],
                recommended_episode_window="1-10",
                chapter_refs=[],
                source_refs=[],
            )
        ]

    def _build_character_bible(self, ip_output: IPDecompositionOutput) -> list[CharacterBibleEntry]:
        entries: list[CharacterBibleEntry] = []
        for character in ip_output.character_roster.characters[:12]:
            entries.append(
                CharacterBibleEntry(
                    character_name=character.name,
                    role_type=character.role_type,
                    public_identity=character.public_identity,
                    hidden_identity=character.hidden_identity,
                    core_desire=character.core_desire,
                    core_wound=character.core_wound,
                    stable_traits=self._derive_traits(character),
                    relationship_axes=self._derive_relationship_axes(character.name, ip_output),
                    do_not_break_rules=self._build_character_guardrails(character),
                    source_refs=character.source_refs or [character.name],
                )
            )
        return entries

    def _build_secret_reveal_table(
        self,
        *,
        ip_output: IPDecompositionOutput,
        chunk_bundle: ChunkExtractionBundle,
        effective_episode_count: int,
    ) -> list[SecretRevealEntry]:
        selected_hooks = self._sample_full_book_hooks(ip_output.hook_table.hooks, max_items=10)
        entries: list[SecretRevealEntry] = []
        for index, hook in enumerate(selected_hooks, start=1):
            priority = "early" if index <= 3 else "mid" if index <= 7 else "late"
            entries.append(
                SecretRevealEntry(
                    secret_id=f"secret_{index:02d}",
                    secret_summary=hook.trigger,
                    current_holders=[],
                    hidden_from=[],
                    reveal_priority=priority,
                    reveal_window_hint=self._reveal_window_from_priority(priority, effective_episode_count),
                    trigger_hint=hook.expected_payoff,
                    chapter_refs=list(hook.source_refs),
                    source_refs=list(hook.source_refs),
                )
            )
        if entries:
            return entries

        fallback_entries: list[SecretRevealEntry] = []
        for index, extraction in enumerate(chunk_bundle.extractions[:4], start=1):
            priority = "early" if index <= 2 else "mid"
            fallback_entries.append(
                SecretRevealEntry(
                    secret_id=f"secret_fallback_{index:02d}",
                    secret_summary=(
                        extraction.carry_forward_questions[0]
                        if extraction.carry_forward_questions
                        else extraction.scope_summary
                    ),
                    current_holders=[],
                    hidden_from=[],
                    reveal_priority=priority,
                    reveal_window_hint=self._reveal_window_from_priority(priority, effective_episode_count),
                    trigger_hint="用于控制后续掉马、反转或关系翻面。",
                    chapter_refs=list(extraction.chapter_refs),
                    source_refs=list(extraction.chapter_refs),
                )
            )
        return fallback_entries

    def _build_chunk_key_events(
        self,
        chunk_events: list[StoryEvent],
        chunk_chapters: list[Chapter],
    ) -> list[str]:
        if chunk_events:
            return [event.title for event in chunk_events[:5]]
        return [chapter.summary for chapter in chunk_chapters[:3]]

    def _build_chunk_story_beats(
        self,
        chunk_events: list[StoryEvent],
        chunk_chapters: list[Chapter],
    ) -> list[str]:
        if chunk_events:
            return [event.summary for event in chunk_events[:5]]
        return [chapter.summary for chapter in chunk_chapters[:3]]

    def _build_chunk_evidence_items(
        self,
        chunk: ChapterChunkRef,
        chunk_chapters: list[Chapter],
        chunk_events: list[StoryEvent],
    ) -> list[ChapterEvidenceItem]:
        evidence_items: list[ChapterEvidenceItem] = []
        for index, event in enumerate(chunk_events[:4], start=1):
            evidence_items.append(
                ChapterEvidenceItem(
                    evidence_id=f"{chunk.chunk_id}_event_{index:02d}",
                    evidence_type=self._evidence_type_from_event(event),
                    summary=event.summary,
                    chapter_refs=list(event.chapter_refs),
                    source_refs=list(event.chapter_refs),
                )
            )
        if evidence_items:
            return evidence_items

        for index, chapter in enumerate(chunk_chapters[:3], start=1):
            evidence_items.append(
                ChapterEvidenceItem(
                    evidence_id=f"{chunk.chunk_id}_chapter_{index:02d}",
                    evidence_type="event",
                    summary=chapter.summary,
                    chapter_refs=[chapter.chapter_id],
                    source_refs=chapter.source_refs or [chapter.chapter_id],
                )
            )
        return evidence_items

    def _build_chunk_major_characters(
        self,
        chunk_chapters: list[Chapter],
        chunk_events: list[StoryEvent],
    ) -> list[str]:
        event_names = [actor for event in chunk_events for actor in event.actors]
        chapter_names = [
            name
            for chapter in chunk_chapters
            for name in extract_character_candidates(
                f"{chapter.title}\n{chapter.summary}\n{chapter.content[:1600]}",
                top_k=4,
            )
        ]
        return self._dedupe(event_names + chapter_names)[:6]

    @staticmethod
    def _build_chunk_confidence(
        *,
        chunk_major_characters: list[str],
        chunk_events: list[StoryEvent],
        chapter_count: int,
    ) -> float:
        confidence = 0.42 + 0.05 * min(len(chunk_events), 6) + 0.04 * min(len(chunk_major_characters), 5)
        if chapter_count >= 2:
            confidence += 0.08
        return round(min(0.98, confidence), 2)

    def _build_relationship_updates(
        self,
        chunk_events: list[StoryEvent],
        ip_output: IPDecompositionOutput,
    ) -> list[str]:
        updates = [
            f"{event.actors[0]}与{event.actors[1]}在“{event.title}”后关系发生变化"
            for event in chunk_events
            if len(event.actors) >= 2
        ]
        if updates:
            return self._dedupe(updates)[:6]

        notes = [
            edge.notes
            for edge in ip_output.relationship_graph.edges
            if any(actor in edge.notes for actor in (edge.from_character, edge.to_character))
        ]
        return self._dedupe(notes)[:4]

    def _build_secret_updates(
        self,
        chapter_ids: list[str],
        chunk_events: list[StoryEvent],
        hook_map: dict[str, list[str]],
    ) -> list[str]:
        updates = [event.summary for event in chunk_events if event.hook_candidate]
        for chapter_id in chapter_ids:
            updates.extend(hook_map.get(chapter_id, []))
        return self._dedupe(updates)[:5]

    def _build_payoff_updates(
        self,
        chapter_ids: list[str],
        chunk_events: list[StoryEvent],
        payoff_map: dict[str, list[str]],
    ) -> list[str]:
        updates = [event.summary for event in chunk_events if event.payoff_value >= 7]
        for chapter_id in chapter_ids:
            updates.extend(payoff_map.get(chapter_id, []))
        return self._dedupe(updates)[:5]

    def _build_carry_forward_questions(
        self,
        chunk_events: list[StoryEvent],
        chapters: list[Chapter],
    ) -> list[str]:
        questions = [
            f"{event.title}之后，谁会先翻盘？"
            for event in chunk_events
            if event.hook_candidate
        ]
        if questions:
            return questions[:4]
        if chapters:
            return [f"{chapters[-1].title}留下的后果会如何继续发酵？"]
        return ["后续关键问题待补充。"]

    def _build_merged_conflicts(
        self,
        ip_output: IPDecompositionOutput,
        chunk_bundle: ChunkExtractionBundle,
    ) -> list[str]:
        sampled_events = self._sample_full_book_events(ip_output.event_table.events, max_items=6)
        conflicts = [event.summary for event in sampled_events if event.conflict_value >= 6]
        if conflicts:
            return conflicts
        return [extraction.scope_summary for extraction in chunk_bundle.extractions[:4]]

    def _build_uncertainty_notes(
        self,
        chunk_bundle: ChunkExtractionBundle,
        global_merge_stable: bool,
    ) -> list[str]:
        notes: list[str] = []
        low_confidence_chunks = [item.chunk_id for item in chunk_bundle.extractions if item.confidence < 0.55]
        if low_confidence_chunks:
            notes.append(f"以下章节块抽取置信度偏低，建议人工复核：{'、'.join(low_confidence_chunks[:8])}")
        if not global_merge_stable:
            notes.append("当前全局归并还未达到稳定标准，正式生产前需继续检查主要人物和主线事件是否一致。")
        if not notes:
            notes.append("全局归并结果稳定，可继续供下游节点读取。")
        return notes

    def _select_batch_evidence(
        self,
        *,
        chunk_bundle: ChunkExtractionBundle,
        episode_start: int,
        episode_end: int,
        effective_episode_count: int,
    ) -> list[ChapterEvidenceItem]:
        if not chunk_bundle.extractions:
            return []
        start_ratio = max(0.0, (episode_start - 1) / max(1, effective_episode_count))
        end_ratio = min(1.0, episode_end / max(1, effective_episode_count))
        total_chunks = len(chunk_bundle.extractions)
        start_index = int(start_ratio * total_chunks)
        end_index = max(start_index + 1, ceil(end_ratio * total_chunks))
        selected = chunk_bundle.extractions[start_index:end_index]
        evidence = [item for extraction in selected for item in extraction.evidence_items]
        return evidence[:10] if evidence else []

    def _select_story_map_for_batch(
        self,
        *,
        global_control: GlobalStoryControl,
        episode_start: int,
        episode_end: int,
        effective_episode_count: int,
    ) -> list[StoryMapBeat]:
        if not global_control.global_story_map:
            return []
        start_ratio = max(0.0, (episode_start - 1) / max(1, effective_episode_count))
        end_ratio = min(1.0, episode_end / max(1, effective_episode_count))
        total = len(global_control.global_story_map)
        start_index = int(start_ratio * total)
        end_index = max(start_index + 1, ceil(end_ratio * total))
        return global_control.global_story_map[start_index:end_index]

    def _select_secrets_for_batch(
        self,
        *,
        global_control: GlobalStoryControl,
        episode_start: int,
        episode_end: int,
        effective_episode_count: int,
    ) -> list[SecretRevealEntry]:
        if episode_end <= max(10, effective_episode_count // 4):
            return [item for item in global_control.secret_reveal_table if item.reveal_priority in {"early", "mid"}][:5]
        return global_control.secret_reveal_table[:5]

    @staticmethod
    def _events_by_chapter(ip_output: IPDecompositionOutput) -> dict[str, list[StoryEvent]]:
        mapping: dict[str, list[StoryEvent]] = {}
        for event in ip_output.event_table.events:
            for chapter_ref in event.chapter_refs:
                mapping.setdefault(chapter_ref, []).append(event)
        return mapping

    @staticmethod
    def _hook_expectation_by_chapter(ip_output: IPDecompositionOutput) -> dict[str, list[str]]:
        mapping: dict[str, list[str]] = {}
        for hook in ip_output.hook_table.hooks:
            for source_ref in hook.source_refs:
                mapping.setdefault(source_ref, []).append(hook.trigger)
        return mapping

    @staticmethod
    def _payoff_by_chapter(ip_output: IPDecompositionOutput) -> dict[str, list[str]]:
        mapping: dict[str, list[str]] = {}
        for payoff in ip_output.payoff_table.payoffs:
            for source_ref in payoff.source_refs:
                mapping.setdefault(source_ref, []).append(payoff.payoff)
        return mapping

    def _derive_traits(self, character) -> list[str]:
        traits = list(character.commercial_function[:2])
        if character.core_wound:
            traits.append("情绪容易被旧伤触发")
        if character.hidden_identity:
            traits.append("身上带有后续可揭露的信息差")
        return self._dedupe(traits)[:4]

    def _derive_relationship_axes(self, character_name: str, ip_output: IPDecompositionOutput) -> list[str]:
        axes = []
        for edge in ip_output.relationship_graph.edges:
            if edge.from_character == character_name or edge.to_character == character_name:
                counterpart = edge.to_character if edge.from_character == character_name else edge.from_character
                axes.append(f"与{counterpart}：{edge.relation_type}")
        return self._dedupe(axes)[:5]

    @staticmethod
    def _build_character_guardrails(character) -> list[str]:
        rules = [f"核心欲望不能丢：{character.core_desire}"]
        if character.hidden_identity:
            rules.append(f"隐藏身份不能提前写穿：{character.hidden_identity}")
        if character.relationship_notes:
            rules.append(character.relationship_notes[0])
        return rules[:4]

    @staticmethod
    def _resolve_story_stage(index: int, total: int) -> str:
        ratio = index / max(1, total)
        if ratio < 0.2:
            return "开局绑定"
        if ratio < 0.5:
            return "升级对撞"
        if ratio < 0.8:
            return "高压反转"
        return "结局回收"

    @staticmethod
    def _build_episode_window_hint(
        *,
        index: int,
        total: int,
        effective_episode_count: int = 100,
    ) -> str:
        start = int(index / max(1, total) * effective_episode_count) + 1
        window = max(4, effective_episode_count // max(4, total))
        end = max(start, min(effective_episode_count, start + window))
        return f"{start}-{end}"

    @staticmethod
    def _resolve_chunk_beat_type(extraction: ChunkExtractionOutput) -> str:
        if extraction.secret_updates:
            return "secret"
        if extraction.payoff_updates:
            return "payoff"
        if extraction.relationship_changes:
            return "relationship"
        return "mainline"

    def _build_pipeline_function(self, beat_type: str, index: int, total: int) -> str:
        stage = self._resolve_story_stage(index, total)
        if beat_type == "secret":
            return f"在{stage}阶段负责埋设或揭露关键信息差。"
        if beat_type == "payoff":
            return f"在{stage}阶段负责兑现爽点、翻盘或公开反杀。"
        if beat_type == "relationship":
            return f"在{stage}阶段推进核心关系拉扯、偏爱或站队变化。"
        return f"在{stage}阶段负责主线推进和冲突升级。"

    @staticmethod
    def _reveal_window_from_priority(priority: str, effective_episode_count: int) -> str:
        if priority == "early":
            return f"1-{min(10, effective_episode_count)}"
        if priority == "mid":
            return f"{max(8, effective_episode_count // 3)}-{max(12, (effective_episode_count * 2) // 3)}"
        return f"{max(20, effective_episode_count - 15)}-{effective_episode_count}"

    @staticmethod
    def _evidence_type_from_event(event: StoryEvent) -> str:
        if event.hook_candidate:
            return "hook"
        if event.payoff_value >= 8:
            return "payoff"
        if len(event.actors) >= 2:
            return "relationship"
        return "event"

    @staticmethod
    def _sample_full_book_events(events: list[StoryEvent], max_items: int) -> list[StoryEvent]:
        if len(events) <= max_items:
            return events
        indices = {
            min(len(events) - 1, round(step * (len(events) - 1) / max(1, max_items - 1)))
            for step in range(max_items)
        }
        return [events[index] for index in sorted(indices)]

    @staticmethod
    def _sample_full_book_hooks(hooks: list, max_items: int) -> list:
        if len(hooks) <= max_items:
            return hooks
        indices = {
            min(len(hooks) - 1, round(step * (len(hooks) - 1) / max(1, max_items - 1)))
            for step in range(max_items)
        }
        return [hooks[index] for index in sorted(indices)]

    @staticmethod
    def _sample_chapters(chapters: list[Chapter], max_items: int) -> list[Chapter]:
        if len(chapters) <= max_items:
            return chapters
        indices = {
            min(len(chapters) - 1, round(step * (len(chapters) - 1) / max(1, max_items - 1)))
            for step in range(max_items)
        }
        return [chapters[index] for index in sorted(indices)]

    @staticmethod
    def _chapter_range_from_chapters(chapters: list[Chapter]) -> str:
        if not chapters:
            return ""
        return f"{chapters[0].chapter_no}-{chapters[-1].chapter_no}"

    @staticmethod
    def _chapter_range_from_chunks(chunks: list[ChapterChunkRef]) -> str:
        if not chunks:
            return ""
        return f"{chunks[0].start_chapter_no}-{chunks[-1].end_chapter_no}"

    def _collect_source_refs_from_chapters(self, chapters: list[Chapter]) -> list[str]:
        refs: list[str] = []
        for chapter in chapters:
            refs.extend(chapter.source_refs or [chapter.chapter_id])
        return self._dedupe(refs)

    @staticmethod
    def _dedupe(items: list[str]) -> list[str]:
        deduped: list[str] = []
        for item in items:
            if item and item not in deduped:
                deduped.append(item)
        return deduped
