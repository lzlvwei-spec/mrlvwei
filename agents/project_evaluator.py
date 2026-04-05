from __future__ import annotations

from statistics import mean

from agents.base import BaseAgent
from schemas.business_rules import (
    ProjectEvaluationDimensionRule,
    ProjectEvaluationRule,
    ResolvedBusinessRules,
)
from schemas.common import NodeName
from schemas.evaluation import (
    EpisodeCountCandidate,
    HardGateCheckResult,
    HardGateResult,
    ProjectEvaluationInput,
    ProjectEvaluationOutput,
    ScoreDimensionResult,
)
from schemas.ip import StoryEvent


MARKET_HEAT_SCORE = {
    "hot": 8.8,
    "rising": 8.0,
    "selective": 6.8,
}


class ProjectEvaluatorAgent(BaseAgent):
    node_name = NodeName.project_evaluator
    prompt_filename = "project_evaluator.md"
    response_model = ProjectEvaluationOutput

    def run(self, payload: ProjectEvaluationInput) -> ProjectEvaluationOutput:
        heuristic_output = self._build_heuristic_output(payload)
        resolved_output, evaluation_source = self._resolve_output(payload, heuristic_output)
        return resolved_output.model_copy(
            update={
                "rule_trace": self._build_rule_trace(
                    payload.resolved_rules,
                    self._collect_metrics(payload),
                    resolved_output.recommended_subgenre,
                    resolved_output.recommended_episode_count,
                    evaluation_source=evaluation_source,
                )
            }
        )

    def _build_heuristic_output(self, payload: ProjectEvaluationInput) -> ProjectEvaluationOutput:
        resolved = payload.resolved_rules
        metrics = self._collect_metrics(payload)
        hard_gate_result = self._evaluate_hard_gates(resolved.project_evaluation, metrics)
        afs_breakdown = self._build_afs_breakdown(payload, metrics)
        hps_breakdown = self._build_hps_breakdown(payload, metrics)
        adaptation_fit_score = round(sum(item.weighted_score for item in afs_breakdown), 2)
        hit_potential_score = round(sum(item.weighted_score for item in hps_breakdown), 2)
        recommended_subgenre = self._recommend_subgenre(payload)
        episode_count_candidates = self._build_episode_count_candidates(
            resolved.project_evaluation,
            metrics["expansion_score"],
            metrics["padding_risk_score"],
        )
        recommended_episode_count = max(
            episode_count_candidates,
            key=lambda item: item.fit_score,
        ).episode_count
        episode_count_reasoning = self._build_episode_count_reasoning(metrics, recommended_episode_count)
        strengths = self._build_strengths(afs_breakdown, hps_breakdown, metrics)
        risks = self._build_risks(hard_gate_result, afs_breakdown, hps_breakdown, metrics)
        go_no_go = self._determine_go_no_go(
            resolved.project_evaluation,
            hard_gate_result,
            adaptation_fit_score,
            hit_potential_score,
        )
        recommendation = self._build_recommendation(
            go_no_go,
            recommended_subgenre,
            recommended_episode_count,
        )

        return ProjectEvaluationOutput(
            hard_gate_result=hard_gate_result,
            adaptation_fit_score=adaptation_fit_score,
            hit_potential_score=hit_potential_score,
            recommendation=recommendation,
            recommended_subgenre=recommended_subgenre,
            recommended_episode_count=recommended_episode_count,
            episode_count_candidates=episode_count_candidates,
            episode_count_reasoning=episode_count_reasoning,
            story_scope_score=round(metrics["story_scope_score"], 2),
            payoff_density_score=round(metrics["payoff_density_score"], 2),
            complexity_score=round(metrics["complexity_score"], 2),
            sustainable_hook_score=round(metrics["sustainable_hook_score"], 2),
            mainline_count=int(metrics["mainline_count"]),
            sideline_count=int(metrics["sideline_count"]),
            high_value_event_count=int(metrics["high_value_event_count"]),
            padding_risk_score=round(metrics["padding_risk_score"], 2),
            strengths=strengths,
            risks=risks,
            go_no_go=go_no_go,
            afs_breakdown=afs_breakdown,
            hps_breakdown=hps_breakdown,
            rule_trace=[],
        )

    def _resolve_output(
        self,
        payload: ProjectEvaluationInput,
        heuristic_output: ProjectEvaluationOutput,
    ) -> tuple[ProjectEvaluationOutput, str]:
        mode = self.settings.project_evaluator_generation_mode
        if mode == "heuristic":
            return heuristic_output, "heuristic"

        last_error: Exception | None = None
        attempts = max(1, self.settings.project_evaluator_model_retries + 1)
        for _ in range(attempts):
            try:
                generated_output = self._generate_output_with_model(payload, heuristic_output)
                normalized = self._normalize_model_output(
                    generated_output=generated_output,
                    heuristic_output=heuristic_output,
                    payload=payload,
                )
                return normalized, "model"
            except Exception as exc:
                last_error = exc

        if self.settings.project_evaluator_model_fallback_to_heuristic:
            error_type = type(last_error).__name__ if last_error else "unknown"
            return heuristic_output, f"heuristic_fallback:{error_type}"
        if last_error is not None:
            raise last_error
        raise RuntimeError("Project evaluator model mode failed without an explicit error.")

    def _generate_output_with_model(
        self,
        payload: ProjectEvaluationInput,
        heuristic_output: ProjectEvaluationOutput,
    ) -> ProjectEvaluationOutput:
        return self.openai_client.structured_response(
            node_name=self.node_name,
            prompt=self.load_prompt(),
            input_payload=self._build_model_input_payload(payload, heuristic_output),
            response_model=ProjectEvaluationOutput,
        )

    def _build_model_input_payload(
        self,
        payload: ProjectEvaluationInput,
        heuristic_output: ProjectEvaluationOutput,
    ) -> dict:
        resolved = payload.resolved_rules
        project_rules = resolved.project_evaluation
        return {
            "task": "Only generate a structured project evaluation for short-drama adaptation.",
            "manifest": payload.manifest.model_dump(mode="json"),
            "chapter_list_summary": {
                "total_chapters": len(payload.chapter_list.chapters),
                "first_chapter_summary": (
                    payload.chapter_list.chapters[0].summary if payload.chapter_list.chapters else ""
                ),
            },
            "ip_output": payload.ip_output.model_dump(mode="json"),
            "global_story_control": payload.global_story_control.model_dump(mode="json") if payload.global_story_control is not None else {},
            "character_bible": payload.character_bible.model_dump(mode="json") if payload.character_bible is not None else {},
            "plot_timeline": payload.plot_timeline.model_dump(mode="json") if payload.plot_timeline is not None else {},
            "full_text_readiness_report": (
                payload.full_text_readiness_report.model_dump(mode="json")
                if payload.full_text_readiness_report is not None
                else {}
            ),
            "resolved_business_rules_summary": {
                "selected_subgenre": resolved.chosen_subgenre,
                "target_audience": resolved.target_audience,
                "hard_gates": [item.model_dump(mode="json") for item in project_rules.hard_gates],
                "afs_dimensions": [item.model_dump(mode="json") for item in project_rules.afs_dimensions],
                "hps_dimensions": [item.model_dump(mode="json") for item in project_rules.hps_dimensions],
                "episode_count_bands": [item.model_dump(mode="json") for item in project_rules.episode_count_bands],
                "decision_thresholds": {
                    key: value.model_dump(mode="json")
                    for key, value in project_rules.decision_thresholds.items()
                },
            },
            "reference_heuristic_evaluation": heuristic_output.model_dump(mode="json"),
            "output_contract": {
                "recommended_episode_count_allowed": [40, 60, 80, 100],
                "go_no_go_allowed": ["go", "conditional_go", "no_go"],
                "required_non_empty_fields": [
                    "hard_gate_result",
                    "adaptation_fit_score",
                    "hit_potential_score",
                    "recommendation",
                    "recommended_subgenre",
                    "recommended_episode_count",
                    "episode_count_candidates",
                    "episode_count_reasoning",
                    "strengths",
                    "risks",
                    "go_no_go",
                    "afs_breakdown",
                    "hps_breakdown",
                ],
            },
        }

    def _normalize_model_output(
        self,
        *,
        generated_output: ProjectEvaluationOutput,
        heuristic_output: ProjectEvaluationOutput,
        payload: ProjectEvaluationInput,
    ) -> ProjectEvaluationOutput:
        recommended_subgenre = generated_output.recommended_subgenre or heuristic_output.recommended_subgenre
        recommended_episode_count = (
            generated_output.recommended_episode_count or heuristic_output.recommended_episode_count
        )
        hard_gate_result = (
            generated_output.hard_gate_result
            if generated_output.hard_gate_result.checks
            else heuristic_output.hard_gate_result
        )
        go_no_go = generated_output.go_no_go
        if payload.full_text_readiness_report is not None and not payload.full_text_readiness_report.gate_passed:
            go_no_go = "no_go"

        return ProjectEvaluationOutput(
            hard_gate_result=hard_gate_result,
            adaptation_fit_score=self._pick_score(
                generated_output.adaptation_fit_score,
                heuristic_output.adaptation_fit_score,
            ),
            hit_potential_score=self._pick_score(
                generated_output.hit_potential_score,
                heuristic_output.hit_potential_score,
            ),
            recommendation=generated_output.recommendation or heuristic_output.recommendation,
            recommended_subgenre=recommended_subgenre,
            recommended_episode_count=recommended_episode_count,
            episode_count_candidates=generated_output.episode_count_candidates or heuristic_output.episode_count_candidates,
            episode_count_reasoning=generated_output.episode_count_reasoning or heuristic_output.episode_count_reasoning,
            story_scope_score=self._pick_score(
                generated_output.story_scope_score,
                heuristic_output.story_scope_score,
            ),
            payoff_density_score=self._pick_score(
                generated_output.payoff_density_score,
                heuristic_output.payoff_density_score,
            ),
            complexity_score=self._pick_score(
                generated_output.complexity_score,
                heuristic_output.complexity_score,
            ),
            sustainable_hook_score=self._pick_score(
                generated_output.sustainable_hook_score,
                heuristic_output.sustainable_hook_score,
            ),
            mainline_count=max(generated_output.mainline_count, heuristic_output.mainline_count),
            sideline_count=max(generated_output.sideline_count, heuristic_output.sideline_count),
            high_value_event_count=max(
                generated_output.high_value_event_count,
                heuristic_output.high_value_event_count,
            ),
            padding_risk_score=self._pick_score(
                generated_output.padding_risk_score,
                heuristic_output.padding_risk_score,
            ),
            strengths=generated_output.strengths or heuristic_output.strengths,
            risks=generated_output.risks or heuristic_output.risks,
            go_no_go=go_no_go,
            afs_breakdown=generated_output.afs_breakdown or heuristic_output.afs_breakdown,
            hps_breakdown=generated_output.hps_breakdown or heuristic_output.hps_breakdown,
            rule_trace=[],
        )

    @staticmethod
    def _pick_score(generated: float, heuristic: float) -> float:
        return round(generated if generated > 0 else heuristic, 2)

    def _collect_metrics(self, payload: ProjectEvaluationInput) -> dict[str, float]:
        manifest = payload.manifest
        roster = payload.ip_output.character_roster.characters
        relationship_edges = payload.ip_output.relationship_graph.edges
        events = payload.ip_output.event_table.events
        hooks = payload.ip_output.hook_table.hooks
        payoffs = payload.ip_output.payoff_table.payoffs
        cuts = payload.ip_output.cut_list.cuts
        global_control = payload.global_story_control
        character_bible = (
            payload.character_bible.characters
            if payload.character_bible is not None
            else (global_control.character_bible if global_control is not None else [])
        )
        plot_timeline = payload.plot_timeline.timeline if payload.plot_timeline is not None else []
        readiness = payload.full_text_readiness_report

        lead_character_count = (
            sum(1 for item in character_bible if item.role_type == "lead")
            if character_bible
            else sum(1 for item in roster if item.role_type == "lead")
        )
        support_character_count = (
            sum(1 for item in character_bible if item.role_type in {"support", "utility"})
            if character_bible
            else sum(1 for item in roster if item.role_type in {"support", "utility"})
        )
        antagonist_count = (
            sum(1 for item in character_bible if item.role_type == "antagonist")
            if character_bible
            else sum(1 for item in roster if item.role_type == "antagonist")
        )
        relationship_intensities = [edge.intensity for edge in relationship_edges] or [5]
        primary_relationship_intensity = max(relationship_intensities)
        average_relationship_intensity = mean(relationship_intensities)
        hidden_identity_count = sum(1 for item in roster if item.hidden_identity)
        commercial_function_completion_ratio = (
            sum(1 for item in roster if item.commercial_function) / max(1, len(roster))
        )
        high_value_event_count = sum(1 for event in events if self._is_high_value_event(event))
        hook_candidate_count = sum(1 for event in events if event.hook_candidate)
        story_map = global_control.global_story_map if global_control is not None else []
        secret_reveal_table = global_control.secret_reveal_table if global_control is not None else []
        story_map_mainline_count = sum(
            1 for beat in story_map if beat.beat_type in {"mainline", "relationship", "secret", "payoff"}
        )
        story_map_sideline_count = sum(1 for beat in story_map if beat.beat_type == "sideline")
        relationship_axis_count = sum(len(item.relationship_axes) for item in character_bible)
        visualizable_event_ratio = (
            sum(1 for event in events if event.visualizable) / max(1, len(events))
        )
        average_conflict_value = mean([event.conflict_value for event in events] or [5])
        average_payoff_value = mean([event.payoff_value for event in events] or [5])
        unique_event_type_count = len({event.event_type for event in events}) or 1
        early_hook_events = sum(1 for event in events[:3] if event.hook_candidate)
        early_payoff_events = sum(1 for event in events[:5] if event.payoff_value >= 7)
        title_keyword_hits = self._count_title_keywords(
            " ".join([manifest.title, manifest.synopsis, *manifest.genre_candidates])
        )
        market_fit_base = MARKET_HEAT_SCORE.get(payload.resolved_rules.subgenre_rule.market_heat, 7.0)
        timeline_event_count = len(plot_timeline) or len(events)

        mainline_count = self._estimate_mainline_count(
            lead_character_count,
            antagonist_count,
            unique_event_type_count,
        )
        mainline_count = max(mainline_count, max(1, story_map_mainline_count // 4) if story_map_mainline_count else 1)
        sideline_count = max(0, min(4, support_character_count + len(cuts), story_map_sideline_count or 4))
        story_scope_score = max(
            0.0,
            min(
                10.0,
                0.8
                + manifest.total_chars / 2500
                + manifest.total_chapters / 6
                + mainline_count * 0.9
                + sideline_count * 0.5
                + high_value_event_count * 0.25
                + len(story_map) * 0.05
                + timeline_event_count / max(1, manifest.total_chapters) * 0.8
            ),
        )
        payoff_density_score = max(
            0.0,
            min(
                10.0,
                1.5
                + len(payoffs) / max(1, len(events)) * 5.0
                + average_payoff_value / 4.0
                + len(payload.resolved_rules.subgenre_rule.frontload_payoffs) * 0.1
                + len(secret_reveal_table) / max(1, len(story_map) or 1) * 1.2
            ),
        )
        complexity_score = max(
            0.0,
            min(
                10.0,
                1.0
                + hidden_identity_count * 0.8
                + len({edge.relation_type for edge in relationship_edges}) * 0.7
                + len(manifest.genre_candidates) * 0.2
                + len(payload.resolved_rules.subgenre_rule.premise_engines) * 0.1
                + len(secret_reveal_table) * 0.18
                + relationship_axis_count * 0.06
            ),
        )
        sustainable_hook_score = max(
            0.0,
            min(
                10.0,
                1.2
                + len(hooks) / max(1, len(events)) * 4.0
                + hook_candidate_count / max(1, len(events)) * 2.0
                + average_conflict_value / 4.5
                + len(secret_reveal_table) / max(1, len(story_map) or 1) * 1.5
            ),
        )
        padding_risk_score = max(
            0.0,
            min(
                10.0,
                7.5
                - manifest.total_chars / 2200
                - manifest.total_chapters / 4.0
                - high_value_event_count * 0.35
                - len(hooks) * 0.25
                - len(payoffs) * 0.35
                + sideline_count * 0.4
                + (1.0 if manifest.source_warnings else 0.0)
                - (0.8 if readiness is not None and readiness.gate_passed else 0.0)
            ),
        )
        expansion_score = max(
            0.0,
            min(
                10.0,
                story_scope_score * 0.35
                + payoff_density_score * 0.25
                + complexity_score * 0.20
                + sustainable_hook_score * 0.20
                - padding_risk_score * 0.12
            ),
        )

        return {
            "lead_character_count": float(lead_character_count),
            "support_character_count": float(support_character_count),
            "antagonist_count": float(antagonist_count),
            "primary_relationship_intensity": float(primary_relationship_intensity),
            "average_relationship_intensity": float(average_relationship_intensity),
            "hidden_identity_count": float(hidden_identity_count),
            "commercial_function_completion_ratio": commercial_function_completion_ratio,
            "high_value_event_count": float(high_value_event_count),
            "hook_candidate_count": float(hook_candidate_count),
            "visualizable_event_ratio": visualizable_event_ratio,
            "average_conflict_value": float(average_conflict_value),
            "average_payoff_value": float(average_payoff_value),
            "event_count": float(len(events)),
            "hook_count": float(len(hooks)),
            "payoff_count": float(len(payoffs)),
            "unique_event_type_count": float(unique_event_type_count),
            "early_hook_events": float(early_hook_events),
            "early_payoff_events": float(early_payoff_events),
            "title_keyword_hits": float(title_keyword_hits),
            "market_fit_base": market_fit_base,
            "source_warning_count": float(len(manifest.source_warnings)),
            "mainline_count": float(mainline_count),
            "sideline_count": float(sideline_count),
            "story_scope_score": story_scope_score,
            "payoff_density_score": payoff_density_score,
            "complexity_score": complexity_score,
            "sustainable_hook_score": sustainable_hook_score,
            "padding_risk_score": padding_risk_score,
            "expansion_score": expansion_score,
            "character_bible_count": float(len(character_bible)),
            "story_map_count": float(len(story_map)),
            "timeline_event_count": float(timeline_event_count),
            "secret_count": float(len(secret_reveal_table)),
            "readiness_gate_passed": 1.0 if readiness is not None and readiness.gate_passed else 0.0,
        }

    def _evaluate_hard_gates(
        self,
        rules: ProjectEvaluationRule,
        metrics: dict[str, float],
    ) -> HardGateResult:
        checks: list[HardGateCheckResult] = []
        failed_gate_ids: list[str] = []

        for rule in rules.hard_gates:
            actual_value = metrics.get(rule.metric, 0.0)
            passed = True
            if rule.min_value is not None and actual_value < rule.min_value:
                passed = False
            if rule.max_value is not None and actual_value > rule.max_value:
                passed = False
            checks.append(
                HardGateCheckResult(
                    gate_id=rule.id,
                    label=rule.label,
                    metric=rule.metric,
                    passed=passed,
                    actual_value=round(actual_value, 2),
                    min_value=rule.min_value,
                    max_value=rule.max_value,
                    description=rule.description,
                )
            )
            if not passed:
                failed_gate_ids.append(rule.id)

        return HardGateResult(
            passed=not failed_gate_ids,
            checks=checks,
            failed_gate_ids=failed_gate_ids,
        )

    def _build_afs_breakdown(
        self,
        payload: ProjectEvaluationInput,
        metrics: dict[str, float],
    ) -> list[ScoreDimensionResult]:
        results: list[ScoreDimensionResult] = []
        for rule in payload.resolved_rules.project_evaluation.afs_dimensions:
            raw_score, reason = self._score_afs_dimension(rule, payload, metrics)
            results.append(
                ScoreDimensionResult(
                    dimension_id=rule.id,
                    label=rule.label,
                    weight=rule.weight,
                    raw_score=round(raw_score, 2),
                    weighted_score=round(raw_score * rule.weight / 10.0, 2),
                    reason=reason,
                )
            )
        return results

    def _build_hps_breakdown(
        self,
        payload: ProjectEvaluationInput,
        metrics: dict[str, float],
    ) -> list[ScoreDimensionResult]:
        results: list[ScoreDimensionResult] = []
        for rule in payload.resolved_rules.project_evaluation.hps_dimensions:
            raw_score, reason = self._score_hps_dimension(rule, payload, metrics)
            results.append(
                ScoreDimensionResult(
                    dimension_id=rule.id,
                    label=rule.label,
                    weight=rule.weight,
                    raw_score=round(raw_score, 2),
                    weighted_score=round(raw_score * rule.weight / 10.0, 2),
                    reason=reason,
                )
            )
        return results

    def _score_afs_dimension(
        self,
        rule: ProjectEvaluationDimensionRule,
        payload: ProjectEvaluationInput,
        metrics: dict[str, float],
    ) -> tuple[float, str]:
        resolved = payload.resolved_rules
        if rule.id == "market_fit":
            score = metrics["market_fit_base"]
            if resolved.chosen_subgenre_source != "default":
                score += 0.7
            if resolved.target_audience_rule is not None:
                score += 0.4
            return self._clamp(score), "结合题材热度、题材匹配来源和目标人群匹配度综合判断。"
        if rule.id == "relationship_engine":
            score = metrics["primary_relationship_intensity"] * 0.55 + metrics["average_relationship_intensity"] * 0.25
            score += 0.8 if metrics["lead_character_count"] >= 2 else 0.0
            score += 0.6 if metrics["antagonist_count"] >= 1 else 0.0
            return self._clamp(score), "核心关系越强、对抗越清晰，越适合短剧持续拉扯。"
        if rule.id == "payoff_density":
            return self._clamp(metrics["payoff_density_score"]), "爽点兑现密度决定前期付费点和中段留存能力。"
        if rule.id == "hook_sustainability":
            return self._clamp(metrics["sustainable_hook_score"]), "钩子密度、冲突值和事件供给一起决定追看能力。"
        if rule.id == "compressibility":
            score = 7.5 + min(1.2, metrics["sideline_count"] * 0.25) - max(0.0, metrics["padding_risk_score"] - 5.0) * 0.6
            return self._clamp(score), "可删支线越清晰、注水风险越低，越适合压缩成短剧。"
        if rule.id == "visualizable_low_cost":
            score = metrics["visualizable_event_ratio"] * 7.0 + min(
                2.0,
                len(resolved.style_guide.scene_rules.preferred_locations) * 0.2,
            )
            return self._clamp(score), "可视化事件和可复用场景越多，越适合低成本拍摄。"
        if rule.id == "character_clarity":
            score = metrics["commercial_function_completion_ratio"] * 6.0 + min(2.0, metrics["lead_character_count"])
            score += 1.0 if metrics["antagonist_count"] >= 1 else 0.0
            return self._clamp(score), "人物商业功能越清楚，越容易服务改编和投流。"
        if rule.id == "pacing_sustainability":
            score = (metrics["payoff_density_score"] + metrics["sustainable_hook_score"]) / 2.0
            score -= metrics["padding_risk_score"] * 0.2
            return self._clamp(score), "爽点、钩子和注水风险一起决定节奏能否稳定撑住。"
        if rule.id == "premium_potential":
            score = metrics["complexity_score"] * 0.55 + metrics["primary_relationship_intensity"] * 0.25
            score += 0.8 if metrics["hidden_identity_count"] >= 1 else 0.0
            return self._clamp(score), "设定层次、角色反差和关系张力越好，精品化空间越高。"
        if rule.id == "compliance_risk":
            score = 8.8 - metrics["source_warning_count"] * 2.0 - max(0.0, metrics["padding_risk_score"] - 7.0) * 0.4
            return self._clamp(score), "源文本风险提示越少，越适合快速推进商业化改编。"
        return 5.0, "当前维度暂用默认中位分。"

    def _score_hps_dimension(
        self,
        rule: ProjectEvaluationDimensionRule,
        payload: ProjectEvaluationInput,
        metrics: dict[str, float],
    ) -> tuple[float, str]:
        resolved = payload.resolved_rules
        if rule.id == "opening_retention":
            score = metrics["average_conflict_value"] * 0.7 + metrics["early_hook_events"] * 1.4
            return self._clamp(score), "前几章冲突越强、钩子越早出现，开篇停留力越高。"
        if rule.id == "first_payoff_speed":
            score = 4.0 + metrics["early_payoff_events"] * 2.0 + len(resolved.subgenre_rule.frontload_payoffs) * 0.4
            return self._clamp(score), "前五个关键节点越早交付回报，越符合短剧首波爽点需求。"
        if rule.id == "title_packaging":
            score = 4.5 + metrics["title_keyword_hits"] * 0.9 + len(resolved.subgenre_rule.recommended_tags) * 0.3
            return self._clamp(score), "标题关键词和题材标签越清晰，越容易做封面和标题包装。"
        if rule.id == "clip_spreadability":
            score = metrics["visualizable_event_ratio"] * 6.0 + metrics["high_value_event_count"] * 0.6
            return self._clamp(score), "高冲突、可视化、可切片的事件越多，传播性越强。"
        if rule.id == "character_discussion":
            score = metrics["primary_relationship_intensity"] * 0.5 + metrics["hidden_identity_count"] * 1.2 + metrics["antagonist_count"] * 1.0
            return self._clamp(score), "角色反差、隐藏身份和对抗关系会直接推高讨论度。"
        if rule.id == "emotional_memory":
            score = (metrics["average_conflict_value"] + metrics["average_payoff_value"]) / 1.8
            score += metrics["primary_relationship_intensity"] * 0.15
            return self._clamp(score), "情绪波峰和关系张力越高，越容易留下记忆点。"
        if rule.id == "differentiation":
            score = 5.0 + metrics["complexity_score"] * 0.35
            score += 1.0 if resolved.subgenre_rule.market_heat == "rising" else 0.0
            score += 0.6 if metrics["title_keyword_hits"] >= 2 else 0.0
            return self._clamp(score), "设定差异化和题材新鲜度决定能否从同类内容里跳出来。"
        return 5.0, "当前维度暂用默认中位分。"

    def _recommend_subgenre(self, payload: ProjectEvaluationInput) -> str:
        if payload.full_text_readiness_report is not None and not payload.full_text_readiness_report.gate_passed:
            return payload.resolved_rules.chosen_subgenre
        overview = payload.global_story_control.overview if payload.global_story_control is not None else payload.manifest.synopsis
        searchable_text = " ".join(
            [
                overview,
                *payload.manifest.genre_candidates,
                *(item.secret_summary for item in (payload.global_story_control.secret_reveal_table if payload.global_story_control is not None else [])[:4]),
            ]
        )
        if any(keyword in searchable_text for keyword in ["读心", "穿书", "系统", "互换", "玄学", "命格"]):
            if payload.resolved_rules.chosen_subgenre in {"urban_sweet", "high_concept_romance"}:
                return payload.resolved_rules.chosen_subgenre
        return payload.resolved_rules.chosen_subgenre

    def _build_episode_count_candidates(
        self,
        rules: ProjectEvaluationRule,
        expansion_score: float,
        padding_risk_score: float,
    ) -> list[EpisodeCountCandidate]:
        candidates: list[EpisodeCountCandidate] = []
        for band in rules.episode_count_bands:
            center = (band.min_score + band.max_score) / 2.0
            fit_score = 10.0 - abs(expansion_score - center) * 2.2
            if band.episode_count > 60:
                fit_score -= max(0.0, padding_risk_score - 5.0) * ((band.episode_count - 60) / 40.0)
            fit_score = self._clamp(fit_score)
            if band.min_score <= expansion_score < band.max_score or (
                band.episode_count == 100 and expansion_score >= band.min_score
            ):
                reason = "故事体量、复杂度和钩子供给最贴近这一档集数。"
            elif band.episode_count > 60:
                reason = "这档更长，但如果事件供给不足，中后段会更容易注水。"
            else:
                reason = "这档更短，节奏更稳，但会压缩部分关系推进和中段波峰。"
            candidates.append(
                EpisodeCountCandidate(
                    episode_count=band.episode_count,
                    fit_score=round(fit_score, 2),
                    reason=reason,
                )
            )
        return candidates

    def _build_episode_count_reasoning(
        self,
        metrics: dict[str, float],
        recommended_episode_count: int,
    ) -> list[str]:
        return [
            f"主线约 {int(metrics['mainline_count'])} 条，辅线约 {int(metrics['sideline_count'])} 条。",
            f"高价值事件约 {int(metrics['high_value_event_count'])} 个，说明中段高潮供给为 {'偏强' if metrics['high_value_event_count'] >= 5 else '中等'}。",
            f"payoff 密度评分 {metrics['payoff_density_score']:.1f}，hook 持续评分 {metrics['sustainable_hook_score']:.1f}。",
            f"设定复杂度评分 {metrics['complexity_score']:.1f}，注水风险评分 {metrics['padding_risk_score']:.1f}。",
            f"综合判断更适合做 {recommended_episode_count} 集。",
        ]

    def _build_strengths(
        self,
        afs_breakdown: list[ScoreDimensionResult],
        hps_breakdown: list[ScoreDimensionResult],
        metrics: dict[str, float],
    ) -> list[str]:
        strengths = [
            f"{item.label}表现较强：{item.reason}"
            for item in sorted(
                [*afs_breakdown, *hps_breakdown],
                key=lambda item: item.raw_score,
                reverse=True,
            )[:3]
            if item.raw_score >= 7.0
        ]
        if metrics["high_value_event_count"] >= 5:
            strengths.append("高价值事件数量充足，适合持续安排中高峰。")
        return strengths[:5] or ["核心关系和事件供给达到短剧改编的基础要求。"]

    def _build_risks(
        self,
        hard_gate_result: HardGateResult,
        afs_breakdown: list[ScoreDimensionResult],
        hps_breakdown: list[ScoreDimensionResult],
        metrics: dict[str, float],
    ) -> list[str]:
        risks = [f"硬门槛未通过：{gate_id}" for gate_id in hard_gate_result.failed_gate_ids]
        low_items = [item.label for item in [*afs_breakdown, *hps_breakdown] if item.raw_score < 5.5]
        if low_items:
            risks.append(f"以下维度偏弱：{', '.join(low_items[:4])}。")
        if metrics["padding_risk_score"] >= 6.5:
            risks.append("中后段存在明显注水风险，建议优先收紧支线。")
        return risks[:5] or ["当前没有明显硬伤，但改编时仍需持续防止桥段重复。"]

    def _determine_go_no_go(
        self,
        rules: ProjectEvaluationRule,
        hard_gate_result: HardGateResult,
        adaptation_fit_score: float,
        hit_potential_score: float,
    ) -> str:
        if not hard_gate_result.passed:
            return "no_go"
        go_rule = rules.decision_thresholds["go"]
        conditional_rule = rules.decision_thresholds["conditional_go"]
        if adaptation_fit_score >= go_rule.min_afs and hit_potential_score >= go_rule.min_hps:
            return "go"
        if adaptation_fit_score >= conditional_rule.min_afs and hit_potential_score >= conditional_rule.min_hps:
            return "conditional_go"
        return "no_go"

    def _build_recommendation(
        self,
        go_no_go: str,
        recommended_subgenre: str,
        recommended_episode_count: int,
    ) -> str:
        if go_no_go == "go":
            return (
                f"建议进入正式改编，优先按 {recommended_subgenre} 方向推进，"
                f"并以 {recommended_episode_count} 集为主规划。"
            )
        if go_no_go == "conditional_go":
            return (
                f"可以进入改编，但建议先收紧支线和节奏，再按 {recommended_subgenre} 方向，"
                f"用 {recommended_episode_count} 集推进。"
            )
        return "当前不建议直接进入完整短剧改编，建议先重做题材定位或结构拆解。"

    def _build_rule_trace(
        self,
        resolved: ResolvedBusinessRules,
        metrics: dict[str, float],
        recommended_subgenre: str,
        recommended_episode_count: int,
        evaluation_source: str,
    ) -> list[str]:
        return [
            f"generation_mode={'model' if evaluation_source == 'model' else 'heuristic'}",
            f"evaluation_source={evaluation_source}",
            f"selected_subgenre={resolved.chosen_subgenre}",
            f"recommended_subgenre={recommended_subgenre}",
            f"recommended_episode_count={recommended_episode_count}",
            f"story_scope_score={metrics['story_scope_score']:.2f}",
            f"payoff_density_score={metrics['payoff_density_score']:.2f}",
            f"complexity_score={metrics['complexity_score']:.2f}",
            f"sustainable_hook_score={metrics['sustainable_hook_score']:.2f}",
            f"padding_risk_score={metrics['padding_risk_score']:.2f}",
            f"story_map_count={int(metrics['story_map_count'])}",
            f"character_bible_count={int(metrics['character_bible_count'])}",
            f"timeline_event_count={int(metrics['timeline_event_count'])}",
            f"secret_count={int(metrics['secret_count'])}",
            f"readiness_gate_passed={bool(metrics['readiness_gate_passed'])}",
        ]

    def _estimate_mainline_count(
        self,
        lead_count: int,
        antagonist_count: int,
        unique_event_type_count: int,
    ) -> int:
        score = 1
        if lead_count >= 2:
            score += 1
        if antagonist_count >= 1:
            score += 1
        if unique_event_type_count >= 3:
            score += 1
        return min(score, 4)

    def _count_title_keywords(self, text: str) -> int:
        keywords = [
            "替嫁",
            "复仇",
            "逆袭",
            "离婚",
            "先婚后爱",
            "契约",
            "打脸",
            "隐婚",
            "掉马",
            "真假身份",
            "豪门",
            "婆媳",
            "重逢",
        ]
        return sum(1 for keyword in keywords if keyword in text)

    def _is_high_value_event(self, event: StoryEvent) -> bool:
        return (
            event.conflict_value + event.payoff_value >= 15
            or (event.visualizable and event.hook_candidate)
            or event.event_type in {"reversal", "reveal", "identity", "conflict"}
        )

    @staticmethod
    def _clamp(value: float, minimum: float = 0.0, maximum: float = 10.0) -> float:
        return max(minimum, min(maximum, value))
