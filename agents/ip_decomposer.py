from __future__ import annotations

from collections import Counter, defaultdict

from agents.base import BaseAgent
from schemas.common import NodeName, TokenUsage
from schemas.ip import (
    CharacterCard,
    CharacterRoster,
    CutItem,
    CutList,
    EventTable,
    HookItem,
    HookTable,
    IPChunkExtraction,
    IPDecompositionInput,
    IPDecompositionOutput,
    PayoffItem,
    PayoffTable,
    RelationshipEdge,
    RelationshipGraph,
    StoryEvent,
)
from services.chunking import chunk_chapters
from services.openai_client import ModelCallRecord
from services.parsing import extract_character_candidates


REVERSAL_KEYWORDS = ("打脸", "反杀", "翻盘", "逆袭", "退婚", "公开", "揭穿", "掉马", "曝光", "断亲", "离婚")
RELATIONSHIP_KEYWORDS = ("闪婚", "协议", "结婚", "婚约", "同居", "救场", "护短", "偏爱", "吃醋", "联手", "站队")
SECRET_KEYWORDS = ("秘密", "身世", "身份", "马甲", "真相", "隐藏", "玄学", "命格", "财阀", "认亲", "血缘")
PUNISHMENT_KEYWORDS = ("惩罚", "报复", "收拾", "下场", "翻车", "代价", "逐出", "封杀", "清算")


class IPDecomposerAgent(BaseAgent):
    node_name = NodeName.ip_decomposer
    prompt_filename = "ip_decomposer.md"
    response_model = IPDecompositionOutput

    def run(self, payload: IPDecompositionInput) -> IPDecompositionOutput:
        chapters = payload.chapter_list.chapters
        if not chapters:
            raise ValueError("IP decomposition requires at least one chapter.")

        chunk_groups = chunk_chapters(chapters, max_chars=4000)
        all_text = "\n".join(
            f"{chapter.title}\n{chapter.summary}\n{chapter.content}"
            for chapter in chapters
        )
        protagonist_candidates = [name for name in payload.manifest.protagonist_candidates if name]
        global_name_candidates = self._dedupe(
            protagonist_candidates + extract_character_candidates(all_text, top_k=18)
        )
        heuristic_output = self._build_heuristic_output(
            payload=payload,
            chunk_groups=chunk_groups,
            global_name_candidates=global_name_candidates,
        )
        resolved_output, decompose_source = self._resolve_output(
            payload=payload,
            chunk_groups=chunk_groups,
            global_name_candidates=global_name_candidates,
            heuristic_output=heuristic_output,
        )
        return resolved_output.model_copy(
            update={
                "rule_trace": self._build_rule_trace(
                    resolved_output,
                    decompose_source=decompose_source,
                )
            }
        )

    def _resolve_output(
        self,
        *,
        payload: IPDecompositionInput,
        chunk_groups: list[list],
        global_name_candidates: list[str],
        heuristic_output: IPDecompositionOutput,
    ) -> tuple[IPDecompositionOutput, str]:
        mode = self.settings.ip_decomposer_generation_mode
        if mode == "heuristic":
            return heuristic_output, "heuristic"

        last_error: Exception | None = None
        attempts = max(1, self.settings.ip_decomposer_model_retries + 1)
        for _ in range(attempts):
            try:
                output = self._build_model_output(
                    payload=payload,
                    chunk_groups=chunk_groups,
                    global_name_candidates=global_name_candidates,
                    heuristic_output=heuristic_output,
                )
                return output, "model"
            except Exception as exc:
                last_error = exc

        if self.settings.ip_decomposer_model_fallback_to_heuristic:
            error_type = type(last_error).__name__ if last_error else "unknown"
            return heuristic_output, f"heuristic_fallback:{error_type}"
        if last_error is not None:
            raise last_error
        raise RuntimeError("IP decomposer model mode failed without an explicit error.")

    def _build_model_output(
        self,
        *,
        payload: IPDecompositionInput,
        chunk_groups: list[list],
        global_name_candidates: list[str],
        heuristic_output: IPDecompositionOutput,
    ) -> IPDecompositionOutput:
        chunk_extractions: list[IPChunkExtraction] = []
        total_input_tokens = 0
        total_output_tokens = 0
        actual_model_id: str | None = None

        for chunk_index, chunk in enumerate(chunk_groups, start=1):
            chapter_refs = [chapter.chapter_id for chapter in chunk]
            chunk_output = self.openai_client.structured_response(
                node_name=self.node_name,
                prompt=self.load_prompt(),
                input_payload=self._build_model_chunk_payload(
                    payload=payload,
                    chunk=chunk,
                    chunk_index=chunk_index,
                    total_chunks=len(chunk_groups),
                    global_name_candidates=global_name_candidates,
                ),
                response_model=IPChunkExtraction,
            )
            chunk_extractions.append(chunk_output)
            call_record = self.openai_client.get_last_call_record()
            total_input_tokens += call_record.token_usage.input_tokens
            total_output_tokens += call_record.token_usage.output_tokens
            if call_record.actual_model_id:
                actual_model_id = call_record.actual_model_id
            if set(chunk_output.chapter_refs) != set(chapter_refs):
                raise RuntimeError(f"Model chunk extraction chapter mismatch for {chunk_output.chunk_id}")

        self.openai_client._last_call_record = ModelCallRecord(
            actual_model_called=bool(chunk_extractions),
            actual_model_id=actual_model_id or self.model_id,
            token_usage=TokenUsage(
                input_tokens=total_input_tokens,
                output_tokens=total_output_tokens,
                total_tokens=total_input_tokens + total_output_tokens,
            ),
        )
        return self._build_output_from_chunk_extractions(
            payload=payload,
            chunk_groups=chunk_groups,
            chunk_extractions=chunk_extractions,
            global_name_candidates=global_name_candidates,
            heuristic_output=heuristic_output,
        )

    def _build_model_chunk_payload(
        self,
        *,
        payload: IPDecompositionInput,
        chunk: list,
        chunk_index: int,
        total_chunks: int,
        global_name_candidates: list[str],
    ) -> dict:
        return {
            "task": "Read only this chapter chunk and extract structured IP decomposition signals.",
            "novel_manifest": payload.manifest.model_dump(mode="json"),
            "chunk_scope": {
                "chunk_id": f"chunk_{chunk_index:02d}",
                "chunk_label": f"章节块 {chunk_index}",
                "start_chapter_no": chunk[0].chapter_no,
                "end_chapter_no": chunk[-1].chapter_no,
                "chapter_refs": [chapter.chapter_id for chapter in chunk],
                "total_chunks": total_chunks,
            },
            "global_name_candidates": global_name_candidates[:12],
            "chapters": [
                {
                    "chapter_id": chapter.chapter_id,
                    "chapter_no": chapter.chapter_no,
                    "title": chapter.title,
                    "summary": chapter.summary,
                    "content_excerpt": chapter.content[:2600],
                    "source_refs": chapter.source_refs,
                }
                for chapter in chunk
            ],
            "output_contract": {
                "must_preserve_chunk_scope": True,
                "must_use_simplified_chinese": True,
                "required_non_empty_fields": [
                    "chunk_id",
                    "chunk_label",
                    "chapter_refs",
                    "major_characters",
                    "key_events",
                    "relationship_changes",
                    "evidence_chapters",
                    "confidence",
                    "scope_summary",
                ],
            },
        }

    def _build_output_from_chunk_extractions(
        self,
        *,
        payload: IPDecompositionInput,
        chunk_groups: list[list],
        chunk_extractions: list[IPChunkExtraction],
        global_name_candidates: list[str],
        heuristic_output: IPDecompositionOutput,
    ) -> IPDecompositionOutput:
        character_frequency: Counter[str] = Counter()
        character_first_ref: dict[str, list[str]] = {}
        chapter_events: list[StoryEvent] = []
        relationship_sources: dict[tuple[str, str], dict[str, object]] = defaultdict(
            lambda: {"count": 0, "notes": [], "source_refs": []}
        )
        hook_texts: list[tuple[str, list[str]]] = []
        payoff_texts: list[tuple[str, list[str]]] = []
        cut_candidates: list[str] = []

        for extraction in chunk_extractions:
            chunk_names = self._dedupe(extraction.major_characters + extraction.new_characters)[:6]
            if not chunk_names:
                chunk_names = global_name_candidates[:2] or ["女主", "男主"]

            for name in chunk_names:
                character_frequency[name] += 1
                character_first_ref.setdefault(name, extraction.evidence_chapters or extraction.chapter_refs)

            source_refs = extraction.evidence_chapters or extraction.chapter_refs
            for index, event_text in enumerate(extraction.key_events[:4], start=1):
                event_type = self._detect_event_type(event_text)
                chapter_events.append(
                    StoryEvent(
                        event_id=f"{extraction.chunk_id}_event_{index:02d}",
                        chapter_refs=source_refs,
                        title=self._build_chunk_event_title(extraction, chunk_names, event_text, event_type),
                        event_type=event_type,
                        actors=chunk_names[:4] or ["女主"],
                        summary=self._short_text(event_text, 42),
                        conflict_value=self._score_conflict(event_text),
                        payoff_value=self._score_payoff(event_text),
                        visualizable=True,
                        hook_candidate=self._detect_hook(event_text, extraction.start_chapter_no),
                    )
                )

            for relation_text in extraction.relationship_changes[:4]:
                relation_names = self._find_names_in_text(relation_text, chunk_names + global_name_candidates)
                if len(relation_names) < 2:
                    relation_names = chunk_names[:2]
                if len(relation_names) < 2:
                    continue
                pair = tuple(sorted(relation_names[:2]))
                relation_state = relationship_sources[pair]
                relation_state["count"] = int(relation_state["count"]) + 1
                relation_state["notes"] = self._dedupe(list(relation_state["notes"]) + [self._short_text(relation_text, 32)])
                relation_state["source_refs"] = self._dedupe(list(relation_state["source_refs"]) + source_refs)

            hook_texts.extend((text, source_refs) for text in extraction.hook_candidates[:3])
            payoff_texts.extend((text, source_refs) for text in extraction.payoff_candidates[:3])
            cut_candidates.extend(extraction.cut_candidates[:2])

        if not chapter_events:
            return heuristic_output

        alias_groups = self._build_alias_groups(list(character_frequency.keys()))
        canonical_map = self._build_canonical_map(alias_groups, character_frequency)
        normalized_events = [self._normalize_event(event, canonical_map) for event in chapter_events]
        normalized_frequency = self._normalize_frequency(character_frequency, canonical_map)
        normalized_first_ref = self._normalize_first_refs(character_first_ref, canonical_map)
        normalized_relationship_sources = self._normalize_relationship_sources(relationship_sources, canonical_map)
        protagonist_candidates = [name for name in payload.manifest.protagonist_candidates if name]
        canonical_names = self._ordered_canonical_names(
            protagonist_candidates=protagonist_candidates,
            canonical_map=canonical_map,
            normalized_frequency=normalized_frequency,
        )

        roster_items = self._build_character_roster(
            canonical_names=canonical_names,
            alias_groups=alias_groups,
            normalized_first_ref=normalized_first_ref,
            normalized_relationship_sources=normalized_relationship_sources,
            normalized_frequency=normalized_frequency,
        )
        relationship_edges = self._build_relationship_graph(normalized_relationship_sources)
        hooks = self._build_hook_table_from_texts(hook_texts) or self._build_hook_table(normalized_events)
        payoffs = self._build_payoff_table_from_texts(payoff_texts) or self._build_payoff_table(normalized_events)
        cuts = self._build_cut_list_from_candidates(cut_candidates) or self._build_cut_list(
            normalized_frequency,
            canonical_names,
            payload.chapter_list.chapters,
        )
        covered_chapter_ids = {chapter.chapter_id for group in chunk_groups for chapter in group}
        full_text_coverage_complete = len(covered_chapter_ids) == len(payload.chapter_list.chapters)
        high_value_events = [
            event
            for event in normalized_events
            if event.conflict_value >= 6 or event.payoff_value >= 7 or event.hook_candidate
        ]
        global_merge_stable = (
            full_text_coverage_complete
            and len(roster_items) >= 2
            and len(high_value_events) >= max(3, min(12, max(1, len(payload.chapter_list.chapters) // 4)))
            and len(relationship_edges) >= 1
        )

        return IPDecompositionOutput(
            character_roster=CharacterRoster(characters=roster_items),
            relationship_graph=RelationshipGraph(edges=relationship_edges),
            event_table=EventTable(events=normalized_events),
            hook_table=HookTable(hooks=hooks),
            payoff_table=PayoffTable(payoffs=payoffs),
            cut_list=CutList(cuts=cuts),
            chunk_count=len(chunk_groups),
            covered_chapter_count=len(covered_chapter_ids),
            total_chapter_count=len(payload.chapter_list.chapters),
            covered_chapter_range=f"{payload.chapter_list.chapters[0].chapter_no}-{payload.chapter_list.chapters[-1].chapter_no}",
            full_text_coverage_complete=full_text_coverage_complete,
            global_merge_stable=global_merge_stable,
            rule_trace=[],
        )

    def _build_heuristic_output(
        self,
        *,
        payload: IPDecompositionInput,
        chunk_groups: list[list],
        global_name_candidates: list[str],
    ) -> IPDecompositionOutput:
        chapters = payload.chapter_list.chapters
        protagonist_candidates = [name for name in payload.manifest.protagonist_candidates if name]
        character_frequency: Counter[str] = Counter()
        character_first_ref: dict[str, list[str]] = {}
        chapter_events: list[StoryEvent] = []
        relationship_sources: dict[tuple[str, str], dict[str, object]] = defaultdict(
            lambda: {"count": 0, "notes": [], "source_refs": []}
        )

        for chunk in chunk_groups:
            chunk_text = "\n".join(
                f"{chapter.title}\n{chapter.summary}\n{chapter.content[:2500]}"
                for chapter in chunk
            )
            chunk_names = self._dedupe(
                extract_character_candidates(chunk_text, top_k=8)
                + [
                    name
                    for name in global_name_candidates
                    if any(name in chapter.content or name in chapter.summary or name in chapter.title for chapter in chunk)
                ]
            )[:6]
            if not chunk_names:
                chunk_names = global_name_candidates[:2] or ["女主", "男主"]

            for chapter in chunk:
                chapter_text = f"{chapter.title}\n{chapter.summary}\n{chapter.content[:3000]}"
                chapter_names = self._dedupe(
                    extract_character_candidates(chapter_text, top_k=5) + chunk_names
                )[:4]
                if not chapter_names:
                    chapter_names = chunk_names[:2] or global_name_candidates[:2] or ["女主"]

                for name in chapter_names:
                    character_frequency[name] += 1
                    character_first_ref.setdefault(name, chapter.source_refs or [chapter.chapter_id])

                event_signal_text = f"{chapter.title}\n{chapter.summary}\n{chapter.content[:1200]}"
                event_type = self._detect_event_type(event_signal_text)
                conflict_value = self._score_conflict(event_signal_text)
                payoff_value = self._score_payoff(event_signal_text)
                hook_candidate = self._detect_hook(event_signal_text, chapter.chapter_no)
                source_refs = chapter.source_refs or [chapter.chapter_id]

                chapter_events.append(
                    StoryEvent(
                        event_id=f"event_{chapter.chapter_no:03d}",
                        chapter_refs=source_refs,
                        title=self._build_event_title(chapter.title, chapter_names, event_type),
                        event_type=event_type,
                        actors=chapter_names[:4] or ["女主"],
                        summary=chapter.summary or chapter.title,
                        conflict_value=conflict_value,
                        payoff_value=payoff_value,
                        visualizable=True,
                        hook_candidate=hook_candidate,
                    )
                )

                if len(chapter_names) >= 2:
                    pair = tuple(sorted(chapter_names[:2]))
                    relation_note = self._build_relationship_note(chapter_names[:2], event_signal_text, event_type)
                    relation_state = relationship_sources[pair]
                    relation_state["count"] = int(relation_state["count"]) + 1
                    if relation_note not in relation_state["notes"]:
                        relation_state["notes"].append(relation_note)
                    relation_state["source_refs"] = self._dedupe(
                        list(relation_state["source_refs"]) + source_refs
                    )

        alias_groups = self._build_alias_groups(list(character_frequency.keys()))
        canonical_map = self._build_canonical_map(alias_groups, character_frequency)
        normalized_events = [self._normalize_event(event, canonical_map) for event in chapter_events]
        normalized_frequency = self._normalize_frequency(character_frequency, canonical_map)
        normalized_first_ref = self._normalize_first_refs(character_first_ref, canonical_map)
        normalized_relationship_sources = self._normalize_relationship_sources(relationship_sources, canonical_map)
        canonical_names = self._ordered_canonical_names(
            protagonist_candidates=protagonist_candidates,
            canonical_map=canonical_map,
            normalized_frequency=normalized_frequency,
        )

        roster_items = self._build_character_roster(
            canonical_names=canonical_names,
            alias_groups=alias_groups,
            normalized_first_ref=normalized_first_ref,
            normalized_relationship_sources=normalized_relationship_sources,
            normalized_frequency=normalized_frequency,
        )
        relationship_edges = self._build_relationship_graph(normalized_relationship_sources)
        hooks = self._build_hook_table(normalized_events)
        payoffs = self._build_payoff_table(normalized_events)
        cut_items = self._build_cut_list(normalized_frequency, canonical_names, chapters)

        covered_chapter_ids = {chapter.chapter_id for group in chunk_groups for chapter in group}
        full_text_coverage_complete = len(covered_chapter_ids) == len(chapters)
        high_value_events = [
            event
            for event in normalized_events
            if event.conflict_value >= 6 or event.payoff_value >= 7 or event.hook_candidate
        ]
        global_merge_stable = (
            full_text_coverage_complete
            and len(roster_items) >= 2
            and len(high_value_events) >= max(3, min(12, max(1, len(chapters) // 4)))
            and len(relationship_edges) >= 1
        )

        return IPDecompositionOutput(
            character_roster=CharacterRoster(characters=roster_items),
            relationship_graph=RelationshipGraph(edges=relationship_edges),
            event_table=EventTable(events=normalized_events),
            hook_table=HookTable(hooks=hooks),
            payoff_table=PayoffTable(payoffs=payoffs),
            cut_list=CutList(cuts=cut_items),
            chunk_count=len(chunk_groups),
            covered_chapter_count=len(covered_chapter_ids),
            total_chapter_count=len(chapters),
            covered_chapter_range=f"{chapters[0].chapter_no}-{chapters[-1].chapter_no}",
            full_text_coverage_complete=full_text_coverage_complete,
            global_merge_stable=global_merge_stable,
            rule_trace=[],
        )

    def _build_rule_trace(
        self,
        output: IPDecompositionOutput,
        *,
        decompose_source: str,
    ) -> list[str]:
        generation_mode = "model" if decompose_source == "model" else "heuristic"
        return [
            f"generation_mode={generation_mode}",
            f"decompose_source={decompose_source}",
            f"chunk_count={output.chunk_count}",
            f"covered_chapter_count={output.covered_chapter_count}",
            f"total_chapter_count={output.total_chapter_count}",
            f"covered_chapter_range={output.covered_chapter_range}",
            f"full_text_coverage_complete={output.full_text_coverage_complete}",
            f"global_merge_stable={output.global_merge_stable}",
        ]

    @staticmethod
    def _short_text(text: str, max_length: int) -> str:
        text = " ".join((text or "").split())
        if len(text) <= max_length:
            return text
        return f"{text[: max_length - 1]}…"

    def _find_names_in_text(self, text: str, candidates: list[str]) -> list[str]:
        return [name for name in self._dedupe(candidates) if name and name in text]

    def _build_chunk_event_title(
        self,
        extraction: IPChunkExtraction,
        chunk_names: list[str],
        event_text: str,
        event_type: str,
    ) -> str:
        if chunk_names:
            return self._short_text(f"{chunk_names[0]}在{extraction.chunk_label}触发{event_type}", 28)
        return self._short_text(event_text or extraction.scope_summary, 28)

    def _build_hook_table_from_texts(self, hook_texts: list[tuple[str, list[str]]]) -> list[HookItem]:
        hooks: list[HookItem] = []
        seen_texts: set[str] = set()
        for index, (text, source_refs) in enumerate(hook_texts, start=1):
            normalized = self._short_text(text, 40)
            if not normalized or normalized in seen_texts:
                continue
            seen_texts.add(normalized)
            hooks.append(
                HookItem(
                    hook_id=f"hook_{index:03d}",
                    label=f"第{index}个钩子",
                    trigger=normalized,
                    expected_payoff=self._build_expected_payoff(
                        StoryEvent(
                            event_id=f"hook_seed_{index:03d}",
                            chapter_refs=source_refs or [f"hook_seed_{index:03d}"],
                            title=normalized,
                            event_type=self._detect_event_type(normalized),
                            actors=["主角"],
                            summary=normalized,
                            conflict_value=self._score_conflict(normalized),
                            payoff_value=self._score_payoff(normalized),
                            visualizable=True,
                            hook_candidate=True,
                        )
                    ),
                    source_refs=source_refs,
                )
            )
        return hooks[:30]

    def _build_payoff_table_from_texts(self, payoff_texts: list[tuple[str, list[str]]]) -> list[PayoffItem]:
        payoffs: list[PayoffItem] = []
        seen_texts: set[str] = set()
        for index, (text, source_refs) in enumerate(payoff_texts, start=1):
            normalized = self._short_text(text, 40)
            if not normalized or normalized in seen_texts:
                continue
            seen_texts.add(normalized)
            payoffs.append(
                PayoffItem(
                    payoff_id=f"payoff_{index:03d}",
                    label=f"第{index}个回报点",
                    setup="来自本段已确认的前置信息",
                    payoff=normalized,
                    source_refs=source_refs,
                )
            )
        return payoffs[:30]

    def _build_cut_list_from_candidates(self, cut_candidates: list[str]) -> list[CutItem]:
        cuts: list[CutItem] = []
        seen_texts: set[str] = set()
        for text in cut_candidates:
            normalized = self._short_text(text, 32)
            if not normalized or normalized in seen_texts:
                continue
            seen_texts.add(normalized)
            cuts.append(
                CutItem(
                    branch_name=normalized,
                    reason="该支线在全文提炼时被识别为可合并或可压缩内容。",
                    impact="压缩后可把篇幅让给主关系、主反转和付费节点。",
                    source_refs=[],
                )
            )
        return cuts[:6]

    def _build_character_roster(
        self,
        *,
        canonical_names: list[str],
        alias_groups: list[list[str]],
        normalized_first_ref: dict[str, list[str]],
        normalized_relationship_sources: dict[tuple[str, str], dict[str, object]],
        normalized_frequency: Counter[str],
    ) -> list[CharacterCard]:
        alias_lookup = {group[0]: group[1:] for group in alias_groups if group}
        roster_items: list[CharacterCard] = []
        for index, name in enumerate(canonical_names[:12]):
            if index == 0:
                role_type = "lead"
            elif index == 1:
                role_type = "lead"
            elif index == 2:
                role_type = "antagonist"
            elif index < 7:
                role_type = "support"
            else:
                role_type = "utility"

            roster_items.append(
                CharacterCard(
                    name=name,
                    aliases=alias_lookup.get(name, []),
                    role_type=role_type,
                    public_identity=self._build_public_identity(name, role_type),
                    hidden_identity=self._build_hidden_identity(name, role_type),
                    core_desire=self._build_core_desire(name, role_type),
                    core_wound=self._build_core_wound(name, role_type),
                    leverage_points=self._build_leverage_points(role_type),
                    commercial_function=self._build_commercial_function(role_type),
                    relationship_notes=self._collect_relationship_notes(name, normalized_relationship_sources),
                    source_refs=normalized_first_ref.get(name, [name]),
                )
            )
        return roster_items or [
            CharacterCard(
                name="女主",
                aliases=[],
                role_type="lead",
                public_identity="故事主视角人物",
                hidden_identity=None,
                core_desire="完成翻盘",
                core_wound="前期长期被压制",
                leverage_points=["身份差", "情绪反击"],
                commercial_function=["承压带入", "反击兑现"],
                relationship_notes=["需要与男主形成稳定主关系"],
                source_refs=["fallback::lead"],
            )
        ]

    def _build_relationship_graph(
        self,
        normalized_relationship_sources: dict[tuple[str, str], dict[str, object]],
    ) -> list[RelationshipEdge]:
        edges: list[RelationshipEdge] = []
        for pair, value in sorted(
            normalized_relationship_sources.items(),
            key=lambda item: int(item[1]["count"]),
            reverse=True,
        )[:16]:
            notes = list(value["notes"])[:2]
            edges.append(
                RelationshipEdge(
                    from_character=pair[0],
                    to_character=pair[1],
                    relation_type=self._resolve_relation_type(" ".join(notes)),
                    intensity=max(4, min(10, 4 + int(value["count"]))),
                    notes=" / ".join(notes) if notes else f"{pair[0]} 与 {pair[1]} 存在持续拉扯",
                    source_refs=list(value["source_refs"])[:8],
                )
            )
        return edges

    def _build_hook_table(self, events: list[StoryEvent]) -> list[HookItem]:
        hooks: list[HookItem] = []
        for index, event in enumerate([item for item in events if item.hook_candidate][:30], start=1):
            hooks.append(
                HookItem(
                    hook_id=f"hook_{index:03d}",
                    label=f"第{index}个钩子",
                    trigger=event.summary,
                    expected_payoff=self._build_expected_payoff(event),
                    source_refs=event.chapter_refs,
                )
            )
        return hooks

    def _build_payoff_table(self, events: list[StoryEvent]) -> list[PayoffItem]:
        payoffs: list[PayoffItem] = []
        for index, event in enumerate([item for item in events if item.payoff_value >= 7][:30], start=1):
            payoffs.append(
                PayoffItem(
                    payoff_id=f"payoff_{index:03d}",
                    label=f"第{index}个回报点",
                    setup=f"来自第{self._chapter_no_from_refs(event.chapter_refs)}章的前置铺垫",
                    payoff=self._build_expected_payoff(event),
                    source_refs=event.chapter_refs,
                )
            )
        return payoffs

    def _build_cut_list(
        self,
        normalized_frequency: Counter[str],
        canonical_names: list[str],
        chapters: list,
    ) -> list[CutItem]:
        low_value_names = [
            name
            for name in canonical_names[6:]
            if normalized_frequency.get(name, 0) <= 2
        ]
        cuts: list[CutItem] = []
        if low_value_names:
            cuts.append(
                CutItem(
                    branch_name="低频支线人物组合",
                    reason=f"{'、'.join(low_value_names[:4])} 出场少，容易稀释主线节奏。",
                    impact="合并后可把篇幅让给主关系、主反转和付费节点。",
                    source_refs=chapters[-1].source_refs or [chapters[-1].chapter_id],
                )
            )
        if not cuts:
            cuts.append(
                CutItem(
                    branch_name="重复情绪拉扯支线",
                    reason="同类误会或拖延桥段过多时，会明显削弱中段转化。",
                    impact="压缩后可增加有效翻盘、身份揭露和关系升级。",
                    source_refs=chapters[-1].source_refs or [chapters[-1].chapter_id],
                )
            )
        return cuts

    @staticmethod
    def _dedupe(items: list[str]) -> list[str]:
        deduped: list[str] = []
        for item in items:
            if item and item not in deduped:
                deduped.append(item)
        return deduped

    @staticmethod
    def _detect_event_type(text: str) -> str:
        if any(keyword in text for keyword in REVERSAL_KEYWORDS):
            return "reversal"
        if any(keyword in text for keyword in RELATIONSHIP_KEYWORDS):
            return "relationship"
        if any(keyword in text for keyword in SECRET_KEYWORDS):
            return "secret"
        if any(keyword in text for keyword in PUNISHMENT_KEYWORDS):
            return "punishment"
        return "conflict"

    @staticmethod
    def _detect_hook(text: str, chapter_no: int) -> bool:
        return (
            any(keyword in text for keyword in SECRET_KEYWORDS + REVERSAL_KEYWORDS + RELATIONSHIP_KEYWORDS)
            or chapter_no % 2 == 1
        )

    @staticmethod
    def _score_conflict(text: str) -> int:
        bonus = (
            sum(1 for keyword in REVERSAL_KEYWORDS if keyword in text)
            + sum(1 for keyword in PUNISHMENT_KEYWORDS if keyword in text)
            + sum(1 for keyword in RELATIONSHIP_KEYWORDS if keyword in text)
        )
        return max(4, min(10, 5 + bonus))

    @staticmethod
    def _score_payoff(text: str) -> int:
        bonus = (
            sum(1 for keyword in REVERSAL_KEYWORDS if keyword in text)
            + sum(1 for keyword in RELATIONSHIP_KEYWORDS if keyword in text)
            + sum(1 for keyword in SECRET_KEYWORDS if keyword in text)
        )
        return max(3, min(10, 4 + bonus))

    @staticmethod
    def _build_event_title(chapter_title: str, chapter_names: list[str], event_type: str) -> str:
        if chapter_names:
            return f"{chapter_names[0]}在《{chapter_title}》触发{event_type}"
        return chapter_title

    @staticmethod
    def _build_relationship_note(names: list[str], text: str, event_type: str) -> str:
        if event_type == "relationship":
            return f"{names[0]}与{names[1]}的绑定关系被进一步推进"
        if event_type == "reversal":
            return f"{names[0]}与{names[1]}因翻盘事件重新站队"
        if event_type == "secret":
            return f"{names[0]}与{names[1]}之间出现新的信息差"
        if event_type == "punishment":
            return f"{names[0]}与{names[1]}进入更直接的对抗清算"
        return f"{names[0]}与{names[1]}的对抗或合作状态发生变化"

    @staticmethod
    def _resolve_relation_type(note_text: str) -> str:
        if "绑定" in note_text or "站队" in note_text:
            return "强绑定关系"
        if "信息差" in note_text:
            return "秘密牵制"
        if "对抗" in note_text or "清算" in note_text:
            return "对立压制"
        return "关系变化"

    @staticmethod
    def _build_expected_payoff(event: StoryEvent) -> str:
        if event.event_type == "reversal":
            return "用于公开翻盘或当众打脸"
        if event.event_type == "relationship":
            return "用于关系升级、偏爱兑现或护短"
        if event.event_type == "secret":
            return "用于身份揭露或真相翻面"
        if event.event_type == "punishment":
            return "用于清算反派或逼出代价"
        return "用于下一阶段的反击兑现"

    @staticmethod
    def _chapter_no_from_refs(chapter_refs: list[str]) -> int | str:
        if not chapter_refs:
            return "-"
        ref = chapter_refs[0]
        digits = "".join(char for char in ref if char.isdigit())
        return int(digits) if digits else ref

    def _build_alias_groups(self, names: list[str]) -> list[list[str]]:
        groups: list[list[str]] = []
        for name in self._dedupe(names):
            merged = False
            for group in groups:
                if any(name == existing or name in existing or existing in name for existing in group):
                    group.append(name)
                    merged = True
                    break
            if not merged:
                groups.append([name])
        return [self._dedupe(group) for group in groups]

    @staticmethod
    def _build_canonical_map(alias_groups: list[list[str]], normalized_frequency: Counter[str]) -> dict[str, str]:
        mapping: dict[str, str] = {}
        for group in alias_groups:
            canonical = max(
                group,
                key=lambda item: (normalized_frequency.get(item, 0), len(item), item),
            )
            for item in group:
                mapping[item] = canonical
        return mapping

    @staticmethod
    def _normalize_event(event: StoryEvent, canonical_map: dict[str, str]) -> StoryEvent:
        return StoryEvent(
            event_id=event.event_id,
            chapter_refs=event.chapter_refs,
            title=event.title,
            event_type=event.event_type,
            actors=[canonical_map.get(actor, actor) for actor in event.actors],
            summary=event.summary,
            conflict_value=event.conflict_value,
            payoff_value=event.payoff_value,
            visualizable=event.visualizable,
            hook_candidate=event.hook_candidate,
        )

    @staticmethod
    def _normalize_frequency(character_frequency: Counter[str], canonical_map: dict[str, str]) -> Counter[str]:
        normalized: Counter[str] = Counter()
        for name, count in character_frequency.items():
            normalized[canonical_map.get(name, name)] += count
        return normalized

    @staticmethod
    def _normalize_first_refs(
        character_first_ref: dict[str, list[str]],
        canonical_map: dict[str, str],
    ) -> dict[str, list[str]]:
        normalized: dict[str, list[str]] = {}
        for name, refs in character_first_ref.items():
            canonical = canonical_map.get(name, name)
            normalized.setdefault(canonical, refs)
        return normalized

    def _normalize_relationship_sources(
        self,
        relationship_sources: dict[tuple[str, str], dict[str, object]],
        canonical_map: dict[str, str],
    ) -> dict[tuple[str, str], dict[str, object]]:
        normalized: dict[tuple[str, str], dict[str, object]] = defaultdict(
            lambda: {"count": 0, "notes": [], "source_refs": []}
        )
        for pair, value in relationship_sources.items():
            canonical_pair = tuple(sorted(canonical_map.get(name, name) for name in pair))
            if canonical_pair[0] == canonical_pair[1]:
                continue
            target = normalized[canonical_pair]
            target["count"] = int(target["count"]) + int(value["count"])
            target["notes"] = self._dedupe(list(target["notes"]) + list(value["notes"]))
            target["source_refs"] = self._dedupe(list(target["source_refs"]) + list(value["source_refs"]))
        return normalized

    def _ordered_canonical_names(
        self,
        *,
        protagonist_candidates: list[str],
        canonical_map: dict[str, str],
        normalized_frequency: Counter[str],
    ) -> list[str]:
        preferred = self._dedupe([canonical_map.get(name, name) for name in protagonist_candidates if name])
        by_frequency = [name for name, _ in normalized_frequency.most_common() if name not in preferred]
        return preferred + by_frequency

    def _collect_relationship_notes(
        self,
        name: str,
        normalized_relationship_sources: dict[tuple[str, str], dict[str, object]],
    ) -> list[str]:
        notes: list[str] = []
        for pair, value in normalized_relationship_sources.items():
            if name in pair:
                counterpart = pair[1] if pair[0] == name else pair[0]
                detail = list(value["notes"])[0] if value["notes"] else "关系持续拉扯"
                notes.append(f"与{counterpart}：{detail}")
        return notes[:4] or [f"{name} 的关系线仍需继续追踪"]

    @staticmethod
    def _build_public_identity(name: str, role_type: str) -> str:
        if role_type == "lead":
            return f"{name}是当前主线中最适合持续跟进的核心人物"
        if role_type == "antagonist":
            return f"{name}是当前主角的主要压迫来源"
        return f"{name}是当前主线中的功能人物"

    @staticmethod
    def _build_hidden_identity(name: str, role_type: str) -> str | None:
        if role_type in {"lead", "antagonist"}:
            return f"{name}身上存在后续可揭露的身份差或信息差"
        return None

    @staticmethod
    def _build_core_desire(name: str, role_type: str) -> str:
        if role_type == "lead":
            return f"{name}想在持续压制中完成翻盘并掌握主动"
        if role_type == "antagonist":
            return f"{name}想继续控制局面并压住主角"
        return f"{name}想维持自己在主线中的既得位置"

    @staticmethod
    def _build_core_wound(name: str, role_type: str) -> str | None:
        if role_type == "lead":
            return f"{name}此前长期处于被低估或被压制的位置"
        if role_type == "antagonist":
            return f"{name}害怕失去既有优势和控制权"
        return None

    @staticmethod
    def _build_leverage_points(role_type: str) -> list[str]:
        if role_type == "lead":
            return ["身份差", "情绪反弹", "公开场合翻盘"]
        if role_type == "antagonist":
            return ["公开压制", "关系操控", "资源卡位"]
        return ["信息补足", "局部助攻", "场面推进"]

    @staticmethod
    def _build_commercial_function(role_type: str) -> list[str]:
        if role_type == "lead":
            return ["承压带入", "反击兑现", "情绪牵引"]
        if role_type == "antagonist":
            return ["制造低谷", "贡献愤怒", "激发反杀"]
        if role_type == "support":
            return ["信息补足", "节奏加速", "助攻关系"]
        return ["补位功能", "承接场次"]
