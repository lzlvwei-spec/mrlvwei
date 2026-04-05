from __future__ import annotations

from agents.base import BaseAgent
from schemas.business_rules import (
    PayoffRule,
    ResolvedBusinessRules,
    SeasonBlockRule,
    SeasonTemplateRule,
)
from schemas.common import NodeName
from schemas.control import PlotTimelineEntry, SecretRevealEntry, StoryMapBeat
from schemas.season import EpisodeCard, EpisodePlannerInput, EpisodePlannerOutput, SeasonPlan


CLIFFHANGER_PATTERNS = [
    "门一开，最不该出现的人回来了。",
    "手机一响，足以翻盘的证据当场弹了出来。",
    "刚有人想解释，另一个身份就被当众掀开了。",
    "看似赢下这一局的人，下一秒就被当场反制。",
    "所有人都以为惩罚结束了，真正的代价才刚开始。",
    "她以为这局尽在掌控，直到发现有人比她更早布好陷阱。",
]


class EpisodePlannerAgent(BaseAgent):
    node_name = NodeName.episode_planner
    prompt_filename = "episode_planner.md"
    response_model = EpisodePlannerOutput

    def run(self, payload: EpisodePlannerInput) -> EpisodePlannerOutput:
        heuristic_output = self._build_heuristic_output(payload)
        resolved_output, plan_source = self._resolve_output(payload, heuristic_output)

        resolved = payload.resolved_rules
        total = resolved.effective_target_length
        season_template = resolved.season_template_rule
        paywall_map = self._build_paywall_map(resolved, total)

        return EpisodePlannerOutput(
            season_plan=resolved_output.season_plan,
            episode_cards=resolved_output.episode_cards,
            rule_trace=self._build_rule_trace(
                payload=payload,
                resolved=resolved,
                season_template=season_template,
                paywall_map=paywall_map,
                plan_source=plan_source,
            ),
        )

    def _resolve_output(
        self,
        payload: EpisodePlannerInput,
        heuristic_output: EpisodePlannerOutput,
    ) -> tuple[EpisodePlannerOutput, str]:
        mode = self.settings.episode_planner_generation_mode
        if mode == "heuristic":
            return heuristic_output, "heuristic"

        last_error: Exception | None = None
        attempts = max(1, self.settings.episode_planner_model_retries + 1)
        for _ in range(attempts):
            try:
                generated_output = self._generate_output_with_model(payload, heuristic_output)
                normalized = self._normalize_model_output(
                    generated_output=generated_output,
                    heuristic_output=heuristic_output,
                    resolved=payload.resolved_rules,
                )
                return normalized, "model"
            except Exception as exc:
                last_error = exc

        if self.settings.episode_planner_model_fallback_to_heuristic:
            error_type = type(last_error).__name__ if last_error else "unknown"
            return heuristic_output, f"heuristic_fallback:{error_type}"
        if last_error is not None:
            raise last_error
        raise RuntimeError("Episode planner model mode failed without an explicit error.")

    def _generate_output_with_model(
        self,
        payload: EpisodePlannerInput,
        heuristic_output: EpisodePlannerOutput,
    ) -> EpisodePlannerOutput:
        return self.openai_client.structured_response(
            node_name=self.node_name,
            prompt=self.load_prompt(),
            input_payload=self._build_model_input_payload(payload, heuristic_output),
            response_model=EpisodePlannerOutput,
        )

    def _build_model_input_payload(
        self,
        payload: EpisodePlannerInput,
        heuristic_output: EpisodePlannerOutput,
    ) -> dict:
        resolved = payload.resolved_rules
        tone_rule = resolved.style_guide.tone_by_subgenre.get(resolved.chosen_subgenre)
        return {
            "task": "只生成结构化中文短剧分集规划。",
            "adaptation_summary": payload.adaptation_strategy.model_dump(mode="json"),
            "character_function_map": payload.character_function_map.model_dump(mode="json"),
            "revenue_beat_plan": payload.revenue_beat_plan.model_dump(mode="json"),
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
                "effective_episode_count": resolved.effective_target_length,
                "season_template_id": resolved.season_template_id,
                "season_template": resolved.season_template_rule.model_dump(mode="json"),
                "subgenre_rule": {
                    "id": resolved.subgenre_rule.id,
                    "mandatory_elements": resolved.subgenre_rule.mandatory_elements,
                    "frontload_payoffs": resolved.subgenre_rule.frontload_payoffs,
                    "premise_engines": resolved.subgenre_rule.premise_engines,
                    "recommended_tags": resolved.subgenre_rule.recommended_tags,
                },
                "payoff_taxonomy": {
                    "payoff_types": [item.model_dump(mode="json") for item in resolved.payoff_taxonomy.payoff_types],
                    "frontload_rules": resolved.payoff_taxonomy.frontload_rules.model_dump(mode="json"),
                    "paywall_rules": resolved.payoff_taxonomy.paywall_rules.model_dump(mode="json"),
                },
                "style_guide": {
                    "scene_rules": resolved.style_guide.scene_rules.model_dump(mode="json"),
                    "tone": tone_rule.model_dump(mode="json") if tone_rule else {},
                },
            },
            "reference_heuristic_plan": heuristic_output.model_dump(mode="json"),
            "output_contract": {
                "total_episodes": resolved.effective_target_length,
                "required_card_fields": [
                    "episode_no",
                    "objective",
                    "conflict",
                    "new_information",
                    "emotional_shift",
                    "payoff",
                    "cliffhanger",
                    "clip_potential",
                    "paywall_candidate",
                    "planning_flags",
                    "source_refs",
                ],
            },
        }

    def _normalize_model_output(
        self,
        *,
        generated_output: EpisodePlannerOutput,
        heuristic_output: EpisodePlannerOutput,
        resolved: ResolvedBusinessRules,
    ) -> EpisodePlannerOutput:
        total = resolved.effective_target_length
        paywall_map = self._build_paywall_map(resolved, total)
        generated_by_episode = {
            card.episode_no: card
            for card in generated_output.episode_cards
            if 1 <= card.episode_no <= total
        }
        heuristic_by_episode = {card.episode_no: card for card in heuristic_output.episode_cards}

        normalized_cards: list[EpisodeCard] = []
        for episode_no in range(1, total + 1):
            reference_card = heuristic_by_episode[episode_no]
            generated_card = generated_by_episode.get(episode_no)
            paywall_candidate = (
                (generated_card.paywall_candidate if generated_card is not None else False)
                or reference_card.paywall_candidate
                or episode_no in paywall_map
            )
            planning_flags = self._merge_flags(
                generated_card.planning_flags if generated_card is not None else [],
                reference_card.planning_flags,
            )
            if paywall_candidate and "paywall_candidate" not in planning_flags:
                planning_flags.append("paywall_candidate")

            normalized_cards.append(
                EpisodeCard(
                    episode_no=episode_no,
                    objective=self._pick_value(generated_card, "objective", reference_card.objective),
                    conflict=self._pick_value(generated_card, "conflict", reference_card.conflict),
                    new_information=self._pick_value(
                        generated_card,
                        "new_information",
                        reference_card.new_information,
                    ),
                    emotional_shift=self._pick_value(
                        generated_card,
                        "emotional_shift",
                        reference_card.emotional_shift,
                    ),
                    payoff=self._pick_value(generated_card, "payoff", reference_card.payoff),
                    cliffhanger=self._pick_value(generated_card, "cliffhanger", reference_card.cliffhanger),
                    clip_potential=(
                        generated_card.clip_potential if generated_card is not None else reference_card.clip_potential
                    ),
                    paywall_candidate=paywall_candidate,
                    planning_flags=planning_flags,
                    source_refs=(
                        generated_card.source_refs
                        if generated_card is not None and generated_card.source_refs
                        else reference_card.source_refs
                    ),
                )
            )

        generated_plan = generated_output.season_plan
        reference_plan = heuristic_output.season_plan
        season_plan = SeasonPlan(
            season_title=generated_plan.season_title or reference_plan.season_title,
            season_hook=generated_plan.season_hook or reference_plan.season_hook,
            total_episodes=total,
            act_breaks=generated_plan.act_breaks or reference_plan.act_breaks,
            escalation_curve=generated_plan.escalation_curve or reference_plan.escalation_curve,
        )
        return EpisodePlannerOutput(
            season_plan=season_plan,
            episode_cards=normalized_cards,
            rule_trace=[],
        )

    def _build_heuristic_output(self, payload: EpisodePlannerInput) -> EpisodePlannerOutput:
        resolved = payload.resolved_rules
        total = resolved.effective_target_length
        lead_a = payload.character_function_map.items[0].character_name
        lead_b = (
            payload.character_function_map.items[1].character_name
            if len(payload.character_function_map.items) > 1
            else "另一位主角"
        )
        season_template = resolved.season_template_rule
        relationship_hint = self._resolve_relationship_hint(payload, lead_a, lead_b)

        frontload_payoffs = self._resolve_frontload_payoffs(resolved)
        paywall_map = self._build_paywall_map(resolved, total)
        episode_cards: list[EpisodeCard] = []

        for episode_no in range(1, total + 1):
            block = self._find_block(season_template, episode_no)
            flags = self._build_planning_flags(episode_no, paywall_map)
            payoff_rule = self._select_payoff_rule(episode_no, resolved, frontload_payoffs)
            story_beat = self._select_story_beat(payload, episode_no)
            timeline_entry = self._select_timeline_entry(payload, episode_no)
            secret_hint = self._select_secret_hint(payload, episode_no)

            episode_cards.append(
                EpisodeCard(
                    episode_no=episode_no,
                    objective=self._build_objective(
                        episode_no,
                        block,
                        lead_a,
                        lead_b,
                        story_beat,
                        timeline_entry,
                    ),
                    conflict=self._build_conflict(
                        episode_no,
                        block,
                        lead_a,
                        lead_b,
                        story_beat,
                        timeline_entry,
                    ),
                    new_information=self._build_new_information(
                        episode_no,
                        block,
                        resolved,
                        story_beat,
                        timeline_entry,
                        secret_hint,
                    ),
                    emotional_shift=self._build_emotional_shift(
                        episode_no,
                        lead_a,
                        lead_b,
                        resolved,
                        relationship_hint,
                    ),
                    payoff=self._build_payoff(
                        episode_no,
                        payoff_rule,
                        flags,
                        story_beat,
                        timeline_entry,
                    ),
                    cliffhanger=self._build_cliffhanger(
                        episode_no,
                        flags,
                        secret_hint,
                        timeline_entry,
                    ),
                    clip_potential=self._build_clip_potential(episode_no, flags, paywall_map),
                    paywall_candidate=episode_no in paywall_map,
                    planning_flags=flags,
                    source_refs=self._select_source_refs(payload, episode_no, story_beat, timeline_entry),
                )
            )

        season_plan = SeasonPlan(
            season_title=payload.adaptation_strategy.short_drama_subgenre,
            season_hook=payload.adaptation_strategy.project_logline,
            total_episodes=total,
            act_breaks=[
                f"{block.range[0]}-{block.range[1]}：{self._translate_block_name(block.name)}"
                for block in season_template.blocks
            ],
            escalation_curve=[" / ".join(block.goals[:2]) for block in season_template.blocks],
        )
        return EpisodePlannerOutput(
            season_plan=season_plan,
            episode_cards=episode_cards,
            rule_trace=[],
        )

    def _resolve_frontload_payoffs(self, resolved: ResolvedBusinessRules) -> list[PayoffRule]:
        payoff_map = {rule.id: rule for rule in resolved.payoff_taxonomy.payoff_types}
        selected = [
            payoff_map[payoff_id]
            for payoff_id in resolved.subgenre_rule.frontload_payoffs
            if payoff_id in payoff_map
        ]
        return selected or resolved.payoff_taxonomy.payoff_types[:3]

    def _build_paywall_map(self, resolved: ResolvedBusinessRules, total: int) -> set[int]:
        paywall_map: set[int] = set()
        first_window = resolved.payoff_taxonomy.paywall_rules.first_paywall_window
        for episode in range(first_window[0], min(total, first_window[1]) + 1):
            if episode == first_window[1]:
                paywall_map.add(episode)
        for start, end in resolved.payoff_taxonomy.paywall_rules.strong_paywall_windows:
            if start > total:
                continue
            paywall_map.add(min(end, total))
        return paywall_map

    def _find_block(self, season_template: SeasonTemplateRule, episode_no: int) -> SeasonBlockRule:
        for block in season_template.blocks:
            if block.range[0] <= episode_no <= block.range[1]:
                return block
        return season_template.blocks[-1]

    def _build_planning_flags(self, episode_no: int, paywall_map: set[int]) -> list[str]:
        flags: list[str] = []
        if episode_no <= 3:
            flags.append("binding_or_core_conflict")
        if episode_no <= 5 and episode_no in {3, 5}:
            flags.append("early_payoff")
        if episode_no in {8, 10}:
            flags.append("major_reversal")
        if episode_no in {9, 10}:
            flags.append("strong_reveal")
        if episode_no in paywall_map:
            flags.append("paywall_candidate")
        if episode_no % 5 == 0:
            flags.append("mid_climax")
        if episode_no % 10 == 0:
            flags.append("major_hook")
        return flags

    def _select_payoff_rule(
        self,
        episode_no: int,
        resolved: ResolvedBusinessRules,
        frontload_payoffs: list[PayoffRule],
    ) -> PayoffRule:
        if episode_no <= 10:
            return frontload_payoffs[(episode_no - 1) % len(frontload_payoffs)]

        payoff_rules = resolved.payoff_taxonomy.payoff_types
        preferred = [rule for rule in payoff_rules if rule.earliest_episode <= episode_no]
        return preferred[(episode_no - 1) % len(preferred)] if preferred else payoff_rules[0]

    def _build_objective(
        self,
        episode_no: int,
        block: SeasonBlockRule,
        lead_a: str,
        lead_b: str,
        story_beat: StoryMapBeat | None,
        timeline_entry: PlotTimelineEntry | None,
    ) -> str:
        if story_beat is not None:
            return f"围绕“{story_beat.label}”推进主线，让{lead_a}和{lead_b}在本集必须做出明确动作。"
        if timeline_entry is not None:
            return f"围绕“{timeline_entry.title}”推进主线，让{lead_a}和{lead_b}在本集必须做出明确动作。"
        if episode_no <= 3:
            return f"{lead_a}必须尽快和{lead_b}形成强绑定，同时把主冲突压到台前。"
        if episode_no <= 10:
            return f"{lead_a}要推进“{block.goals[0]}”，并在第一次中型翻盘前打出一次看得见的反击。"
        return f"{lead_a}继续推进“{block.goals[0]}”和“{block.goals[1]}”，把主线稳定往前拽。"

    def _build_conflict(
        self,
        episode_no: int,
        block: SeasonBlockRule,
        lead_a: str,
        lead_b: str,
        story_beat: StoryMapBeat | None,
        timeline_entry: PlotTimelineEntry | None,
    ) -> str:
        if story_beat is not None:
            return f"“{story_beat.summary}”把{lead_a}和{lead_b}同时推上冲突位，谁先让步谁就先失控。"
        if timeline_entry is not None:
            return f"“{timeline_entry.summary}”把{lead_a}和{lead_b}同时推上冲突位，谁先让步谁就先失控。"
        if episode_no <= 3:
            return f"{lead_a}和{lead_b}被迫靠近，但外部压力让这段关系始终处在失控边缘。"
        if episode_no <= 10:
            return f"旧压力没有解决，新阻碍继续加码，{lead_a}和{lead_b}之间的信任再次被撕开。"
        return f"“{block.goals[1]}”不断升级，主角必须在感情、筹码和生存之间做更狠的选择。"

    def _build_new_information(
        self,
        episode_no: int,
        block: SeasonBlockRule,
        resolved: ResolvedBusinessRules,
        story_beat: StoryMapBeat | None,
        timeline_entry: PlotTimelineEntry | None,
        secret_hint: SecretRevealEntry | None,
    ) -> str:
        if secret_hint is not None:
            return f"本集新增信息围绕“{secret_hint.secret_summary}”，并把揭露窗口压向{secret_hint.reveal_window_hint}。"
        if story_beat is not None:
            return f"本集新增信息围绕“{story_beat.label}”：{story_beat.summary}"
        if timeline_entry is not None:
            return f"本集新增信息围绕“{timeline_entry.title}”：{timeline_entry.summary}"
        mandatory = resolved.subgenre_rule.mandatory_elements
        if episode_no <= len(mandatory):
            return f"本集兑现一条硬要求：{mandatory[episode_no - 1]}。"
        if episode_no in {8, 10}:
            return "更强的身份差或信息差正式浮出水面，局势开始翻面。"
        return f"故事进入“{self._translate_block_name(block.name)}”阶段，并围绕“{block.goals[-1]}”补充关键信息。"

    def _build_emotional_shift(
        self,
        episode_no: int,
        lead_a: str,
        lead_b: str,
        resolved: ResolvedBusinessRules,
        relationship_hint: str,
    ) -> str:
        tones = resolved.style_guide.tone_by_subgenre.get(resolved.chosen_subgenre)
        tone_items = tones.tone if tones else ["拉扯", "反击", "推进"]
        tone = tone_items[(episode_no - 1) % len(tone_items)]
        if episode_no <= 3:
            return f"{lead_a}和{lead_b}围绕“{relationship_hint}”从试探走向绑定，情绪关键词是“{tone}”。"
        if episode_no <= 10:
            return f"{lead_a}先承压再反击，{lead_b}从旁观转向站队，核心关系仍围绕“{relationship_hint}”推进。"
        return f"关系继续被拉扯并升级，核心关系轴仍是“{relationship_hint}”，情绪关键词是“{tone}”。"

    def _build_payoff(
        self,
        episode_no: int,
        payoff_rule: PayoffRule,
        flags: list[str],
        story_beat: StoryMapBeat | None,
        timeline_entry: PlotTimelineEntry | None,
    ) -> str:
        if story_beat is not None and story_beat.beat_type in {"payoff", "relationship"}:
            return f"围绕“{story_beat.label}”兑现一次{payoff_rule.name}，并把回报做成观众能直接感到爽的场面。"
        if timeline_entry is not None:
            return f"围绕“{timeline_entry.title}”兑现一次{payoff_rule.name}，让回报直接改变当集局面。"
        if "major_reversal" in flags:
            return f"兑现“{payoff_rule.name}”，并把它做成一次中型翻盘。"
        if "strong_reveal" in flags:
            return f"兑现“{payoff_rule.name}”，再叠加一次更强的身份或信息揭露。"
        if "early_payoff" in flags:
            return f"尽早兑现“{payoff_rule.name}”，避免开局连续受压却没有回报。"
        return f"本集核心回报是“{payoff_rule.name}”。"

    def _build_cliffhanger(
        self,
        episode_no: int,
        flags: list[str],
        secret_hint: SecretRevealEntry | None,
        timeline_entry: PlotTimelineEntry | None,
    ) -> str:
        pattern = CLIFFHANGER_PATTERNS[(episode_no - 1) % len(CLIFFHANGER_PATTERNS)]
        if secret_hint is not None:
            pattern = f"“{secret_hint.secret_summary}”突然被推到台前，下一步谁先拆穿谁先失手。"
        elif timeline_entry is not None:
            pattern = f"“{timeline_entry.title}”刚被掀开一角，真正的代价下一秒才到。"
        if "major_hook" in flags:
            return f"第{episode_no}集收在一个大钩子上：{pattern}"
        if "paywall_candidate" in flags:
            return f"第{episode_no}集收在一个付费钩子上：{pattern}"
        return f"第{episode_no}集收在一个追看钩子上：{pattern}"

    def _build_clip_potential(self, episode_no: int, flags: list[str], paywall_map: set[int]) -> str:
        if "major_reversal" in flags or "strong_reveal" in flags or episode_no in paywall_map:
            return "high"
        if episode_no <= 5 or episode_no % 5 == 0:
            return "high"
        if episode_no % 7 == 0:
            return "low"
        return "medium"

    def _select_story_beat(self, payload: EpisodePlannerInput, episode_no: int) -> StoryMapBeat | None:
        story_map = payload.global_story_control.global_story_map
        if not story_map:
            return None
        index = min(
            len(story_map) - 1,
            max(0, int((episode_no - 1) / max(1, payload.resolved_rules.effective_target_length) * len(story_map))),
        )
        return story_map[index]

    def _select_timeline_entry(self, payload: EpisodePlannerInput, episode_no: int) -> PlotTimelineEntry | None:
        timeline = payload.plot_timeline.timeline if payload.plot_timeline is not None else []
        if not timeline:
            return None
        total = max(1, payload.resolved_rules.effective_target_length - 1)
        index = round((episode_no - 1) / total * max(0, len(timeline) - 1))
        return timeline[min(len(timeline) - 1, max(0, index))]

    def _resolve_relationship_hint(
        self,
        payload: EpisodePlannerInput,
        lead_a: str,
        lead_b: str,
    ) -> str:
        if payload.character_bible is not None:
            hints: list[str] = []
            for entry in payload.character_bible.characters:
                if entry.character_name in {lead_a, lead_b}:
                    hints.extend(entry.relationship_axes[:2])
            if hints:
                return hints[0]
        if payload.global_story_control.main_conflicts:
            return payload.global_story_control.main_conflicts[0]
        return payload.adaptation_strategy.core_relationship_engine

    def _select_secret_hint(self, payload: EpisodePlannerInput, episode_no: int) -> SecretRevealEntry | None:
        secrets = payload.global_story_control.secret_reveal_table
        if not secrets:
            return None
        if episode_no <= 10:
            early = [item for item in secrets if item.reveal_priority in {"early", "mid"}]
            return early[min(len(early) - 1, max(0, episode_no // 4))] if early else secrets[0]
        return secrets[min(len(secrets) - 1, max(0, episode_no // 10))]

    def _select_source_refs(
        self,
        payload: EpisodePlannerInput,
        episode_no: int,
        story_beat: StoryMapBeat | None,
        timeline_entry: PlotTimelineEntry | None,
    ) -> list[str]:
        if story_beat is not None and story_beat.source_refs:
            return story_beat.source_refs
        if timeline_entry is not None and timeline_entry.source_refs:
            return timeline_entry.source_refs
        beat_index = min(
            len(payload.revenue_beat_plan.beats) - 1,
            max(0, (episode_no - 1) // 8),
        )
        return payload.revenue_beat_plan.beats[beat_index].source_refs

    @staticmethod
    def _translate_block_name(block_name: str) -> str:
        return {
            "setup_binding": "开局绑定",
            "escalation": "持续升级",
            "monetization_core": "付费主段",
            "collapse_and_rebuild": "崩盘反冲",
            "settlement": "最终回收",
        }.get(block_name, block_name)

    def _build_rule_trace(
        self,
        *,
        payload: EpisodePlannerInput,
        resolved: ResolvedBusinessRules,
        season_template: SeasonTemplateRule,
        paywall_map: set[int],
        plan_source: str,
    ) -> list[str]:
        character_bible_count = (
            payload.character_bible.total_characters
            if payload.character_bible is not None
            else len(payload.global_story_control.character_bible)
        )
        timeline_event_count = payload.plot_timeline.total_events if payload.plot_timeline is not None else 0
        readiness_status = (
            payload.full_text_readiness_report.gate_passed
            if payload.full_text_readiness_report is not None
            else False
        )
        return [
            f"generation_mode={self.settings.episode_planner_generation_mode}",
            f"plan_source={plan_source}",
            f"planning_mode={resolved.planning_mode}",
            f"effective_episode_count={resolved.effective_target_length}",
            f"season_template={resolved.season_template_id}",
            f"subgenre={resolved.subgenre_rule.id}",
            f"opening_rules={', '.join(season_template.opening_rules.keys())}",
            f"mandatory_elements={', '.join(resolved.subgenre_rule.mandatory_elements[:3])}",
            f"frontload_payoffs={', '.join(resolved.subgenre_rule.frontload_payoffs)}",
            f"paywall_eps={', '.join(str(ep) for ep in sorted(paywall_map)[:8])}",
            f"global_story_map_beats={len(payload.global_story_control.global_story_map)}",
            f"character_bible_entries={character_bible_count}",
            f"timeline_event_count={timeline_event_count}",
            f"secret_reveal_entries={len(payload.global_story_control.secret_reveal_table)}",
            f"readiness_gate_passed={readiness_status}",
        ]

    @staticmethod
    def _pick_value(card: EpisodeCard | None, field_name: str, fallback: str) -> str:
        if card is None:
            return fallback
        value = getattr(card, field_name)
        return value or fallback

    @staticmethod
    def _merge_flags(primary: list[str], fallback: list[str]) -> list[str]:
        merged: list[str] = []
        for flag in [*primary, *fallback]:
            if flag and flag not in merged:
                merged.append(flag)
        return merged
