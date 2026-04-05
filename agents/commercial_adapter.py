from __future__ import annotations

from agents.base import BaseAgent
from schemas.adaptation import (
    AdaptationStrategy,
    CharacterFunction,
    CharacterFunctionMap,
    CommercialAdapterInput,
    CommercialAdapterOutput,
    CorePremise,
    EpisodeCountCandidate,
    EpisodeCountPlan,
    ProjectEvaluationSummary,
    RevenueBeat,
    RevenueBeatPlan,
    RiskItem,
    RiskRegister,
)
from schemas.business_rules import CharacterRoleDetail, ResolvedBusinessRules, SubgenreRule
from schemas.common import NodeName
from schemas.control import GlobalStoryControl
from schemas.evaluation import ProjectEvaluationOutput
from schemas.ip import CharacterCard


class CommercialAdapterAgent(BaseAgent):
    node_name = NodeName.commercial_adapter
    prompt_filename = "commercial_adapter.md"
    response_model = CommercialAdapterOutput

    def run(self, payload: CommercialAdapterInput) -> CommercialAdapterOutput:
        resolved = payload.resolved_rules
        roster = payload.ip_output.character_roster.characters
        lead_a = roster[0] if roster else self._fallback_character("女主")
        lead_b = roster[1] if len(roster) > 1 else self._fallback_character("男主")
        antagonist = self._pick_antagonist(roster)
        source_refs = self._collect_source_refs(roster)

        episode_count_plan = self._build_episode_count_plan(payload.project_evaluation)
        heuristic_strategy = self._build_heuristic_strategy(
            payload=payload,
            resolved=resolved,
            lead_a=lead_a,
            lead_b=lead_b,
            antagonist=antagonist,
            source_refs=source_refs,
            episode_count_plan=episode_count_plan,
        )
        adaptation_strategy, strategy_source = self._resolve_strategy(payload, heuristic_strategy)
        project_evaluation_summary = self._build_project_evaluation_summary(payload.project_evaluation)

        function_map = CharacterFunctionMap(items=self._build_character_function_map(roster, resolved))
        core_premise = self._build_core_premise(
            adaptation_strategy=adaptation_strategy,
            lead_a=lead_a,
            lead_b=lead_b,
            antagonist=antagonist,
            resolved=resolved,
            source_refs=source_refs,
        )
        revenue_beat_plan = RevenueBeatPlan(
            beats=self._build_revenue_beats(
                resolved=resolved,
                monetization_beats=adaptation_strategy.monetization_beats,
                source_refs=source_refs,
                episode_count_plan=episode_count_plan,
            )
        )
        risk_register = RiskRegister(items=self._build_risk_register(resolved, episode_count_plan))
        rule_trace = self._build_rule_trace(
            payload=payload,
            resolved=resolved,
            project_evaluation=payload.project_evaluation,
            adaptation_strategy=adaptation_strategy,
            episode_count_plan=episode_count_plan,
            strategy_source=strategy_source,
        )

        return CommercialAdapterOutput(
            adaptation_strategy=adaptation_strategy,
            core_premise=core_premise,
            character_function_map=function_map,
            revenue_beat_plan=revenue_beat_plan,
            risk_register=risk_register,
            episode_count_plan=episode_count_plan,
            project_evaluation_summary=project_evaluation_summary,
            rule_trace=rule_trace,
        )

    def _resolve_strategy(
        self,
        payload: CommercialAdapterInput,
        heuristic_strategy: AdaptationStrategy,
    ) -> tuple[AdaptationStrategy, str]:
        mode = self.settings.commercial_adapter_generation_mode
        if mode == "heuristic":
            return heuristic_strategy, "heuristic"

        last_error: Exception | None = None
        attempts = max(1, self.settings.commercial_adapter_model_retries + 1)
        for _ in range(attempts):
            try:
                generated_strategy = self._generate_strategy_with_model(payload, heuristic_strategy)
                normalized = self._normalize_model_strategy(
                    generated_strategy=generated_strategy,
                    heuristic_strategy=heuristic_strategy,
                    resolved=payload.resolved_rules,
                )
                return normalized, "model"
            except Exception as exc:
                last_error = exc

        if self.settings.commercial_adapter_model_fallback_to_heuristic:
            return heuristic_strategy, f"heuristic_fallback:{type(last_error).__name__ if last_error else 'unknown'}"
        if last_error is not None:
            raise last_error
        raise RuntimeError("Commercial adapter model mode failed without an explicit error.")

    def _generate_strategy_with_model(
        self,
        payload: CommercialAdapterInput,
        heuristic_strategy: AdaptationStrategy,
    ) -> AdaptationStrategy:
        return self.openai_client.structured_response(
            node_name=self.node_name,
            prompt=self.load_prompt(),
            input_payload=self._build_model_input_payload(payload, heuristic_strategy),
            response_model=AdaptationStrategy,
        )

    def _build_model_input_payload(
        self,
        payload: CommercialAdapterInput,
        heuristic_strategy: AdaptationStrategy,
    ) -> dict:
        resolved = payload.resolved_rules
        return {
            "task": "Generate a commercial short-drama adaptation strategy only.",
            "novel_manifest": payload.manifest.model_dump(mode="json"),
            "ip_decomposition": payload.ip_output.model_dump(mode="json"),
            "global_story_control": payload.global_story_control.model_dump(mode="json"),
            "character_bible": payload.character_bible.model_dump(mode="json") if payload.character_bible is not None else {},
            "plot_timeline": payload.plot_timeline.model_dump(mode="json") if payload.plot_timeline is not None else {},
            "full_text_readiness_report": (
                payload.full_text_readiness_report.model_dump(mode="json")
                if payload.full_text_readiness_report is not None
                else {}
            ),
            "resolved_business_rules_summary": {
                "chosen_subgenre": resolved.chosen_subgenre,
                "target_audience": self._format_target_audience(resolved),
                "subgenre_rule": resolved.subgenre_rule.model_dump(mode="json"),
                "character_functions": {
                    "global_rules": resolved.character_functions.global_character_rules.model_dump(mode="json"),
                    "roles": {
                        role_name: role_rule.model_dump(mode="json")
                        for role_name, role_rule in resolved.character_functions.roles.items()
                    },
                    "relationship_engines": [item.model_dump(mode="json") for item in resolved.character_functions.relationship_engines],
                },
                "payoff_taxonomy": {
                    "payoff_types": [item.model_dump(mode="json") for item in resolved.payoff_taxonomy.payoff_types],
                    "paywall_rules": resolved.payoff_taxonomy.paywall_rules.model_dump(mode="json"),
                },
                "style_guide": {
                    "preferred_locations": resolved.style_guide.scene_rules.preferred_locations,
                    "tone": resolved.style_guide.tone_by_subgenre.get(resolved.chosen_subgenre).model_dump(mode="json")
                    if resolved.style_guide.tone_by_subgenre.get(resolved.chosen_subgenre)
                    else {},
                },
            },
            "project_evaluator_summary": payload.project_evaluation.model_dump(mode="json"),
            "reference_heuristic_strategy": heuristic_strategy.model_dump(mode="json"),
            "output_contract": {
                "must_match_subgenre": resolved.chosen_subgenre,
                "must_include_source_refs": heuristic_strategy.source_refs,
                "required_non_empty_fields": [
                    "project_logline",
                    "target_audience",
                    "short_drama_subgenre",
                    "core_relationship_engine",
                    "primary_emotional_loop",
                    "must_keep_elements",
                    "must_cut_elements",
                    "frontloaded_payoffs",
                    "monetization_beats",
                    "production_constraints",
                ],
            },
        }

    def _normalize_model_strategy(
        self,
        *,
        generated_strategy: AdaptationStrategy,
        heuristic_strategy: AdaptationStrategy,
        resolved: ResolvedBusinessRules,
    ) -> AdaptationStrategy:
        return AdaptationStrategy(
            project_logline=generated_strategy.project_logline or heuristic_strategy.project_logline,
            target_audience=self._format_target_audience(resolved),
            short_drama_subgenre=resolved.chosen_subgenre,
            core_relationship_engine=generated_strategy.core_relationship_engine or heuristic_strategy.core_relationship_engine,
            primary_emotional_loop=generated_strategy.primary_emotional_loop or heuristic_strategy.primary_emotional_loop,
            must_keep_elements=generated_strategy.must_keep_elements or heuristic_strategy.must_keep_elements,
            must_cut_elements=generated_strategy.must_cut_elements or heuristic_strategy.must_cut_elements,
            merged_roles=generated_strategy.merged_roles or heuristic_strategy.merged_roles,
            frontloaded_payoffs=generated_strategy.frontloaded_payoffs or heuristic_strategy.frontloaded_payoffs,
            monetization_beats=generated_strategy.monetization_beats or heuristic_strategy.monetization_beats,
            production_constraints=generated_strategy.production_constraints or heuristic_strategy.production_constraints,
            source_refs=heuristic_strategy.source_refs or generated_strategy.source_refs,
        )

    def _build_heuristic_strategy(
        self,
        *,
        payload: CommercialAdapterInput,
        resolved: ResolvedBusinessRules,
        lead_a: CharacterCard,
        lead_b: CharacterCard,
        antagonist: CharacterCard,
        source_refs: list[str],
        episode_count_plan: EpisodeCountPlan,
    ) -> AdaptationStrategy:
        frontloaded_payoffs = self._resolve_frontloaded_payoffs(resolved)
        must_keep_elements = self._resolve_must_keep_elements(payload, resolved.subgenre_rule)
        must_cut_elements = self._resolve_must_cut_elements(payload, resolved.subgenre_rule)
        merged_roles = self._resolve_merged_roles(payload.ip_output.character_roster.characters)
        primary_emotional_loop = self._resolve_primary_emotional_loop(
            payload=payload,
            global_story_control=payload.global_story_control,
            resolved=resolved,
            lead_a=lead_a,
            lead_b=lead_b,
        )
        core_relationship_engine = self._resolve_relationship_engine(payload, resolved)
        monetization_beats = self._resolve_monetization_beats(payload, resolved, frontloaded_payoffs, episode_count_plan)
        production_constraints = self._resolve_production_constraints(payload, resolved, episode_count_plan)

        return AdaptationStrategy(
            project_logline=(
                f"{lead_a.name}在“{payload.global_story_control.overview[:24]}”的全文控制下，被迫与{lead_b.name}形成"
                f"{core_relationship_engine}，并在{antagonist.name}持续施压中完成反击和关系升级。"
            ),
            target_audience=self._format_target_audience(resolved),
            short_drama_subgenre=resolved.chosen_subgenre,
            core_relationship_engine=core_relationship_engine,
            primary_emotional_loop=primary_emotional_loop,
            must_keep_elements=must_keep_elements,
            must_cut_elements=must_cut_elements,
            merged_roles=merged_roles,
            frontloaded_payoffs=frontloaded_payoffs,
            monetization_beats=monetization_beats,
            production_constraints=production_constraints,
            source_refs=source_refs,
        )

    def _build_episode_count_plan(self, evaluation: ProjectEvaluationOutput) -> EpisodeCountPlan:
        return EpisodeCountPlan(
            recommended_episode_count=evaluation.recommended_episode_count,
            episode_count_candidates=[
                EpisodeCountCandidate(
                    episode_count=item.episode_count,
                    fit_score=item.fit_score,
                    reason=item.reason,
                )
                for item in evaluation.episode_count_candidates
            ],
            episode_count_reasoning=list(evaluation.episode_count_reasoning),
            story_scope_score=evaluation.story_scope_score,
            payoff_density_score=evaluation.payoff_density_score,
            complexity_score=evaluation.complexity_score,
            sustainable_hook_score=evaluation.sustainable_hook_score,
            mainline_count=evaluation.mainline_count,
            sideline_count=evaluation.sideline_count,
            high_value_event_count=evaluation.high_value_event_count,
            padding_risk_score=evaluation.padding_risk_score,
        )

    def _build_project_evaluation_summary(
        self,
        project_evaluation: ProjectEvaluationOutput,
    ) -> ProjectEvaluationSummary:
        return ProjectEvaluationSummary(
            go_no_go=project_evaluation.go_no_go,
            recommended_episode_count=project_evaluation.recommended_episode_count,
            episode_count_reasoning=list(project_evaluation.episode_count_reasoning),
            recommendation=project_evaluation.recommendation,
        )

    def _build_core_premise(
        self,
        *,
        adaptation_strategy: AdaptationStrategy,
        lead_a: CharacterCard,
        lead_b: CharacterCard,
        antagonist: CharacterCard,
        resolved: ResolvedBusinessRules,
        source_refs: list[str],
    ) -> CorePremise:
        frontload_preview = ", ".join(adaptation_strategy.frontloaded_payoffs[:3])
        return CorePremise(
            logline=adaptation_strategy.project_logline,
            promise_of_the_show=(
                f"先用{resolved.subgenre_rule.market_heat}题材建立强绑定关系，"
                f"再用{frontload_preview}持续兑现短剧爽点。"
            ),
            opening_hook=(
                f"前段先把{lead_a.name}推入最低点，再用{lead_b.name}和{antagonist.name}"
                "同时制造压迫与选择。"
            ),
            ending_payoff=(
                f"{lead_a.name}与{lead_b.name}完成关系回收，同时公开击穿{antagonist.name}的最终布局。"
            ),
            source_refs=source_refs,
        )

    def _resolve_frontloaded_payoffs(self, resolved: ResolvedBusinessRules) -> list[str]:
        payoff_map = {item.id: item for item in resolved.payoff_taxonomy.payoff_types}
        selected: list[str] = []
        for payoff_id in resolved.subgenre_rule.frontload_payoffs:
            payoff = payoff_map.get(payoff_id)
            if payoff is not None:
                selected.append(f"{payoff.name}({payoff_id})")
        if selected:
            return selected
        fallback = resolved.payoff_taxonomy.payoff_types[:3]
        return [f"{item.name}({item.id})" for item in fallback]

    def _resolve_must_keep_elements(
        self,
        payload: CommercialAdapterInput,
        subgenre_rule: SubgenreRule,
    ) -> list[str]:
        if payload.global_story_control.must_keep_candidates:
            return self._dedupe_strings(
                [
                    *payload.global_story_control.must_keep_candidates,
                    *subgenre_rule.mandatory_elements[:2],
                ]
            )[:6]
        story_map_items = [beat.label for beat in payload.global_story_control.global_story_map[:4]]
        timeline_items = (
            [item.title for item in payload.plot_timeline.timeline[:3]]
            if payload.plot_timeline is not None
            else []
        )
        if story_map_items:
            return self._dedupe_strings([*story_map_items, *timeline_items, *subgenre_rule.mandatory_elements[:2]])[:6]
        event_titles = [event.title for event in payload.ip_output.event_table.events[:3]]
        return [*event_titles, *subgenre_rule.mandatory_elements[:2]]

    def _resolve_must_cut_elements(
        self,
        payload: CommercialAdapterInput,
        subgenre_rule: SubgenreRule,
    ) -> list[str]:
        low_priority_beats = [
            beat.label
            for beat in payload.global_story_control.global_story_map
            if beat.beat_type == "sideline"
        ][:2]
        cut_items = [cut.branch_name for cut in payload.ip_output.cut_list.cuts]
        return [*cut_items, *low_priority_beats, *subgenre_rule.avoid_patterns[:2]]

    def _resolve_merged_roles(self, roster: list[CharacterCard]) -> list[str]:
        support_names = [character.name for character in roster if character.role_type in {"support", "utility"}]
        if len(support_names) <= 1:
            return support_names
        return [f"{support_names[0]}整合{', '.join(support_names[1:])}的辅助功能"]

    def _resolve_primary_emotional_loop(
        self,
        *,
        payload: CommercialAdapterInput,
        global_story_control: GlobalStoryControl,
        resolved: ResolvedBusinessRules,
        lead_a: CharacterCard,
        lead_b: CharacterCard,
    ) -> list[str]:
        tones = resolved.style_guide.tone_by_subgenre.get(resolved.chosen_subgenre)
        tone_items = tones.tone[:3] if tones else []
        conflict_hint = global_story_control.main_conflicts[0] if global_story_control.main_conflicts else "外部压力持续升级"
        relationship_axes: list[str] = []
        if payload.character_bible is not None:
            for item in payload.character_bible.characters[:2]:
                relationship_axes.extend(item.relationship_axes[:2])
        timeline_hint = (
            payload.plot_timeline.timeline[min(2, len(payload.plot_timeline.timeline) - 1)].summary
            if payload.plot_timeline is not None and payload.plot_timeline.timeline
            else conflict_hint
        )
        return [
            f"{lead_a.name}承压进入关系，并被迫面对：{conflict_hint}",
            f"{lead_b.name}兑现站队与偏爱，关系从试探走向绑定",
            *(relationship_axes[:2] or [f"关系围绕“{timeline_hint[:28]}”持续升温或翻面"]),
            *tone_items,
            "每次回报兑现后，都要继续抛出更强追看问题",
        ]

    def _resolve_relationship_engine(
        self,
        payload: CommercialAdapterInput,
        resolved: ResolvedBusinessRules,
    ) -> str:
        if payload.character_bible is not None:
            lead_entries = [item for item in payload.character_bible.characters if item.role_type == "lead"]
            for entry in lead_entries:
                if entry.relationship_axes:
                    return entry.relationship_axes[0]
        searchable_text = " ".join(
            [
                resolved.subgenre_rule.id,
                *resolved.subgenre_rule.premise_engines,
                *resolved.subgenre_rule.recommended_tags,
                *(edge.relation_type for edge in payload.ip_output.relationship_graph.edges),
                *(edge.notes for edge in payload.ip_output.relationship_graph.edges),
            ]
        )
        best_rule = None
        best_score = -1
        for rule in resolved.character_functions.relationship_engines:
            score = sum(1 for example in rule.examples if example and example in searchable_text)
            if score > best_score:
                best_rule = rule
                best_score = score
        if best_rule is None:
            return (
                payload.ip_output.relationship_graph.edges[0].relation_type
                if payload.ip_output.relationship_graph.edges
                else "强绑定关系"
            )
        example = best_rule.examples[0] if best_rule.examples else best_rule.id
        return f"{best_rule.id}: {example}"

    def _resolve_monetization_beats(
        self,
        payload: CommercialAdapterInput,
        resolved: ResolvedBusinessRules,
        frontloaded_payoffs: list[str],
        episode_count_plan: EpisodeCountPlan,
    ) -> list[str]:
        paywall_windows = [
            window
            for window in resolved.payoff_taxonomy.paywall_rules.strong_paywall_windows
            if window[0] <= episode_count_plan.recommended_episode_count
        ]
        if not paywall_windows:
            paywall_windows = resolved.payoff_taxonomy.paywall_rules.strong_paywall_windows[:2]
        beats: list[str] = []
        reveal_items = payload.global_story_control.secret_reveal_table[: max(2, min(5, len(paywall_windows)))]
        timeline_items = (
            payload.plot_timeline.timeline[: max(2, min(5, len(paywall_windows)))]
            if payload.plot_timeline is not None
            else []
        )
        for index, window in enumerate(paywall_windows, start=1):
            payoff = frontloaded_payoffs[(index - 1) % len(frontloaded_payoffs)]
            reveal_hint = reveal_items[index - 1].secret_summary if index - 1 < len(reveal_items) else ""
            timeline_hint = timeline_items[index - 1].title if index - 1 < len(timeline_items) else ""
            beats.append(
                f"{window[0]}-{window[1]}集重点放大{payoff}，前一集制造急问号，后一集交付局部回收；"
                f"优先围绕“{reveal_hint or timeline_hint or '关系翻面'}”设计付费断点。"
            )
        return beats[: max(2, min(4, len(beats)))]

    def _resolve_production_constraints(
        self,
        payload: CommercialAdapterInput,
        resolved: ResolvedBusinessRules,
        episode_count_plan: EpisodeCountPlan,
    ) -> list[str]:
        locations = resolved.style_guide.scene_rules.preferred_locations[:4]
        constraints = [
            f"优先使用高复用场景：{', '.join(locations)}",
            "关系冲突优先用双人或三人对撞场完成。",
            f"本次推荐集数为 {episode_count_plan.recommended_episode_count} 集，避免为拉长集数保留无效支线。",
        ]
        if payload.full_text_readiness_report is not None and payload.full_text_readiness_report.gate_passed:
            constraints.append(
                f"全文理解已覆盖 {payload.full_text_readiness_report.covered_chapter_range}，后续改编不得脱离这条主线因果链。"
            )
        return constraints

    def _build_character_function_map(
        self,
        roster: list[CharacterCard],
        resolved: ResolvedBusinessRules,
    ) -> list[CharacterFunction]:
        items: list[CharacterFunction] = []
        for index, character in enumerate(roster):
            role_rule = self._pick_character_role_rule(character, index, resolved)
            functions = role_rule.commercial_functions or ["推动主线"]
            items.append(
                CharacterFunction(
                    character_name=character.name,
                    merged_from=[],
                    function_in_plot=" / ".join(functions[:2]),
                    monetization_role=" / ".join(functions[:2]),
                    chemistry_axis=self._build_chemistry_axis(character, roster),
                    keep=index < 4 or character.role_type in {"lead", "antagonist"},
                    source_refs=character.source_refs,
                )
            )
        return items

    def _build_revenue_beats(
        self,
        *,
        resolved: ResolvedBusinessRules,
        monetization_beats: list[str],
        source_refs: list[str],
        episode_count_plan: EpisodeCountPlan,
    ) -> list[RevenueBeat]:
        valid_windows = [
            window
            for window in resolved.payoff_taxonomy.paywall_rules.strong_paywall_windows
            if window[0] <= episode_count_plan.recommended_episode_count
        ]
        if not valid_windows:
            valid_windows = resolved.payoff_taxonomy.paywall_rules.strong_paywall_windows[:1]
        beats: list[RevenueBeat] = []
        for index, description in enumerate(monetization_beats, start=1):
            window = valid_windows[min(index - 1, len(valid_windows) - 1)]
            beats.append(
                RevenueBeat(
                    beat_no=index,
                    description=description,
                    intended_episode_range=f"{window[0]}-{window[1]}",
                    paywall_reason="利用规则定义的付费窗口，在强钩子后切停并在下一集给局部兑现。",
                    source_refs=source_refs,
                )
            )
        return beats

    def _build_risk_register(
        self,
        resolved: ResolvedBusinessRules,
        episode_count_plan: EpisodeCountPlan,
    ) -> list[RiskItem]:
        return [
            RiskItem(
                risk="前期关系绑定不够快，无法兑现所选题材的开局效率。",
                severity="high",
                mitigation="严格执行所选 subgenre 的前 5 集 mandatory elements。",
            ),
            RiskItem(
                risk="配角功能重复，稀释主线冲突。",
                severity="medium",
                mitigation="按照 character_functions 规则合并重复 support / utility 角色。",
            ),
            RiskItem(
                risk=f"如果硬拉到超过 {episode_count_plan.recommended_episode_count} 集，注水风险会明显升高。",
                severity="high" if episode_count_plan.padding_risk_score >= 5 else "medium",
                mitigation="以推荐集数为主，再把高价值事件优先前置。",
            ),
        ]

    def _build_rule_trace(
        self,
        *,
        payload: CommercialAdapterInput,
        resolved: ResolvedBusinessRules,
        project_evaluation: ProjectEvaluationOutput,
        adaptation_strategy: AdaptationStrategy,
        episode_count_plan: EpisodeCountPlan,
        strategy_source: str,
    ) -> list[str]:
        character_bible_count = (
            payload.character_bible.total_characters
            if payload.character_bible is not None
            else len(payload.global_story_control.character_bible)
        )
        timeline_event_count = (
            payload.plot_timeline.total_events
            if payload.plot_timeline is not None
            else len(payload.ip_output.event_table.events)
        )
        readiness_status = (
            payload.full_text_readiness_report.gate_passed
            if payload.full_text_readiness_report is not None
            else False
        )
        return [
            f"generation_mode={self.settings.commercial_adapter_generation_mode}",
            f"strategy_source={strategy_source}",
            f"selected_subgenre_rule={resolved.subgenre_rule.id}",
            f"selected_target_audience={resolved.target_audience}",
            f"project_evaluation_go_no_go={project_evaluation.go_no_go}",
            f"project_evaluation_afs={project_evaluation.adaptation_fit_score}",
            f"project_evaluation_hps={project_evaluation.hit_potential_score}",
            f"frontload_payoffs={', '.join(adaptation_strategy.frontloaded_payoffs)}",
            f"character_rules={', '.join(sorted(resolved.character_functions.roles.keys()))}",
            f"recommended_episode_count={episode_count_plan.recommended_episode_count}",
            f"story_scope_score={episode_count_plan.story_scope_score}",
            f"padding_risk_score={episode_count_plan.padding_risk_score}",
            f"global_story_map_beats={len(payload.global_story_control.global_story_map)}",
            f"character_bible_entries={character_bible_count}",
            f"timeline_event_count={timeline_event_count}",
            f"secret_reveal_entries={len(payload.global_story_control.secret_reveal_table)}",
            f"readiness_gate_passed={readiness_status}",
        ]

    def _pick_character_role_rule(
        self,
        character: CharacterCard,
        index: int,
        resolved: ResolvedBusinessRules,
    ) -> CharacterRoleDetail:
        roles = resolved.character_functions.roles
        if character.role_type == "antagonist":
            return roles["antagonist"]
        if character.role_type == "lead":
            return roles["female_lead"] if index == 0 else roles["male_lead"]
        return roles["supporter"]

    def _pick_antagonist(self, roster: list[CharacterCard]) -> CharacterCard:
        for character in roster:
            if character.role_type == "antagonist":
                return character
        if len(roster) > 2:
            return roster[2]
        return self._fallback_character("反派")

    def _build_chemistry_axis(self, character: CharacterCard, roster: list[CharacterCard]) -> str:
        if len(roster) >= 2 and character.role_type == "lead":
            return f"{roster[0].name} / {roster[1].name}"
        if roster:
            return f"对抗 {roster[0].name}"
        return "主线关系"

    def _format_target_audience(self, resolved: ResolvedBusinessRules) -> str:
        if resolved.target_audience_rule is None:
            return resolved.target_audience
        return f"{resolved.target_audience_rule.id}: {resolved.target_audience_rule.description}"

    def _collect_source_refs(self, roster: list[CharacterCard]) -> list[str]:
        refs: list[str] = []
        for character in roster[:4]:
            for ref in character.source_refs:
                if ref not in refs:
                    refs.append(ref)
        return refs

    @staticmethod
    def _dedupe_strings(items: list[str]) -> list[str]:
        deduped: list[str] = []
        for item in items:
            cleaned = (item or "").strip()
            if cleaned and cleaned not in deduped:
                deduped.append(cleaned)
        return deduped

    @staticmethod
    def _fallback_character(name: str) -> CharacterCard:
        return CharacterCard(
            name=name,
            aliases=[],
            role_type="lead" if name != "反派" else "antagonist",
            public_identity=f"{name}身份待明确",
            hidden_identity=None,
            core_desire=f"{name}要完成翻盘",
            core_wound=None,
            leverage_points=[],
            commercial_function=[],
            relationship_notes=[],
            source_refs=[],
        )
