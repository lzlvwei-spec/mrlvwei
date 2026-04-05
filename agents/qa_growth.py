from __future__ import annotations

from math import ceil

from agents.base import BaseAgent
from schemas.business_rules import ResolvedBusinessRules, SeasonTemplateRule
from schemas.common import NodeName
from schemas.qa import (
    EpisodeScore,
    GrowthPackage,
    QAGrowthInput,
    QAGrowthOutput,
    QualityReport,
    RevisionItem,
    RevisionPlan,
)


class QAGrowthAgent(BaseAgent):
    node_name = NodeName.qa_growth
    prompt_filename = "qa_growth.md"
    response_model = QAGrowthOutput

    def run(self, payload: QAGrowthInput) -> QAGrowthOutput:
        metrics = self._collect_runtime_metrics(payload)
        heuristic_output = self._build_heuristic_output(payload, metrics)
        resolved_output, qa_source = self._resolve_output(payload, heuristic_output)
        return QAGrowthOutput(
            quality_report=resolved_output.quality_report,
            growth_package=resolved_output.growth_package,
            revision_plan=resolved_output.revision_plan,
            episode_scores=resolved_output.episode_scores,
            rule_trace=self._build_rule_trace(
                payload=payload,
                qa_source=qa_source,
                **metrics,
            ),
        )

    def _resolve_output(
        self,
        payload: QAGrowthInput,
        heuristic_output: QAGrowthOutput,
    ) -> tuple[QAGrowthOutput, str]:
        mode = self.settings.qa_growth_generation_mode
        if mode == "heuristic":
            return heuristic_output, "heuristic"

        last_error: Exception | None = None
        attempts = max(1, self.settings.qa_growth_model_retries + 1)
        for _ in range(attempts):
            try:
                generated_output = self._generate_output_with_model(payload, heuristic_output)
                normalized_output = self._normalize_model_output(
                    generated_output=generated_output,
                    heuristic_output=heuristic_output,
                    payload=payload,
                )
                return normalized_output, "model"
            except Exception as exc:
                last_error = exc

        if self.settings.qa_growth_model_fallback_to_heuristic:
            error_type = type(last_error).__name__ if last_error else "unknown"
            return heuristic_output, f"heuristic_fallback:{error_type}"
        if last_error is not None:
            raise last_error
        raise RuntimeError("QA growth model mode failed without an explicit error.")

    def _generate_output_with_model(
        self,
        payload: QAGrowthInput,
        heuristic_output: QAGrowthOutput,
    ) -> QAGrowthOutput:
        return self.openai_client.structured_response(
            node_name=self.node_name,
            prompt=self.load_prompt(),
            input_payload=self._build_model_input_payload(payload, heuristic_output),
            response_model=QAGrowthOutput,
        )

    def _build_model_input_payload(
        self,
        payload: QAGrowthInput,
        heuristic_output: QAGrowthOutput,
    ) -> dict:
        resolved = payload.resolved_rules
        tone_rule = resolved.style_guide.tone_by_subgenre.get(resolved.chosen_subgenre)
        return {
            "task": "只生成规则驱动的中文质检报告和增长包。",
            "resolved_business_rules_summary": {
                "chosen_subgenre": resolved.chosen_subgenre,
                "actual_episode_count": payload.season_plan.total_episodes,
                "season_template_id": resolved.season_template_id,
                "season_template": resolved.season_template_rule.model_dump(mode="json"),
                "subgenre_rule": resolved.subgenre_rule.model_dump(mode="json"),
                "qa_thresholds": resolved.qa_thresholds.quality_thresholds.model_dump(mode="json"),
                "payoff_taxonomy": {
                    "payoff_types": [item.model_dump(mode="json") for item in resolved.payoff_taxonomy.payoff_types],
                    "paywall_rules": resolved.payoff_taxonomy.paywall_rules.model_dump(mode="json"),
                },
                "style_guide": {
                    "dialogue_rules": resolved.style_guide.dialogue_rules.model_dump(mode="json"),
                    "scene_rules": resolved.style_guide.scene_rules.model_dump(mode="json"),
                    "tone": tone_rule.model_dump(mode="json") if tone_rule else {},
                },
            },
            "episode_summary": {
                "season_plan": payload.season_plan.model_dump(mode="json"),
                "episode_cards": [card.model_dump(mode="json") for card in payload.episode_cards],
            },
            "script_summary": {
                "episode_scripts": [script.model_dump(mode="json") for script in payload.episode_scripts],
                "adaptation_strategy": payload.adaptation_strategy.model_dump(mode="json"),
            },
            "reference_heuristic_qa": heuristic_output.model_dump(mode="json"),
            "output_contract": {
                "minimum_cover_titles": 30,
                "recommended_episodes_within": payload.season_plan.total_episodes,
                "required_score_fields": [
                    "overall_score",
                    "pacing_score",
                    "hook_density_score",
                    "character_consistency_score",
                    "monetization_readiness_score",
                ],
            },
        }

    def _normalize_model_output(
        self,
        *,
        generated_output: QAGrowthOutput,
        heuristic_output: QAGrowthOutput,
        payload: QAGrowthInput,
    ) -> QAGrowthOutput:
        heuristic_report = heuristic_output.quality_report
        generated_report = generated_output.quality_report
        quality_report = QualityReport(
            overall_score=self._pick_score(generated_report.overall_score, heuristic_report.overall_score),
            pacing_score=self._pick_score(generated_report.pacing_score, heuristic_report.pacing_score),
            hook_density_score=self._pick_score(
                generated_report.hook_density_score,
                heuristic_report.hook_density_score,
            ),
            character_consistency_score=self._pick_score(
                generated_report.character_consistency_score,
                heuristic_report.character_consistency_score,
            ),
            monetization_readiness_score=self._pick_score(
                generated_report.monetization_readiness_score,
                heuristic_report.monetization_readiness_score,
            ),
            issues=generated_report.issues or heuristic_report.issues,
            fixes=generated_report.fixes or heuristic_report.fixes,
        )

        heuristic_growth = heuristic_output.growth_package
        generated_growth = generated_output.growth_package
        recommended_episodes = [
            episode_no
            for episode_no in generated_growth.recommended_episodes
            if 1 <= episode_no <= payload.season_plan.total_episodes
        ]
        growth_package = GrowthPackage(
            cover_titles=(
                generated_growth.cover_titles
                if len(generated_growth.cover_titles) >= 30
                else heuristic_growth.cover_titles
            ),
            clip_points=generated_growth.clip_points or heuristic_growth.clip_points,
            tags=generated_growth.tags or heuristic_growth.tags,
            standout_moments=generated_growth.standout_moments or heuristic_growth.standout_moments,
            recommended_episodes=recommended_episodes or heuristic_growth.recommended_episodes,
        )

        revision_plan = (
            generated_output.revision_plan
            if generated_output.revision_plan.items
            else heuristic_output.revision_plan
        )
        episode_scores = self._normalize_episode_scores(
            generated_output.episode_scores,
            heuristic_output.episode_scores,
        )
        return QAGrowthOutput(
            quality_report=quality_report,
            growth_package=growth_package,
            revision_plan=revision_plan,
            episode_scores=episode_scores,
            rule_trace=[],
        )

    def _build_heuristic_output(
        self,
        payload: QAGrowthInput,
        metrics: dict,
    ) -> QAGrowthOutput:
        pacing_score = self._score_pacing(
            payload=payload,
            early_payoff_ok=metrics["early_payoff_ok"],
            major_reversal_ok=metrics["major_reversal_ok"],
            average_scenes_per_ep=metrics["average_scenes_per_ep"],
            observed_mid_climax_count=metrics["observed_mid_climax_count"],
            required_mid_climax_count=metrics["required_mid_climax_count"],
        )
        hook_density_score = self._score_hook_density(
            payload=payload,
            hook_density_ratio=metrics["hook_density_ratio"],
            exit_hook_rate=metrics["exit_hook_rate"],
            clip_high_ratio=metrics["clip_high_ratio"],
            observed_major_hook_count=metrics["observed_major_hook_count"],
            required_major_hook_count=metrics["required_major_hook_count"],
        )
        character_consistency_score = self._score_character_consistency(payload)
        monetization_readiness_score = self._score_monetization(
            payload=payload,
            paywall_count_first_window=metrics["paywall_count_first_window"],
            required_paywall_count=metrics["required_paywall_count"],
            early_payoff_ok=metrics["early_payoff_ok"],
            major_reversal_ok=metrics["major_reversal_ok"],
        )
        overall_score = round(
            (
                pacing_score
                + hook_density_score
                + character_consistency_score
                + monetization_readiness_score
            )
            / 4,
            2,
        )
        issues, fixes = self._build_issues_and_fixes(payload=payload, **metrics)
        quality_report = QualityReport(
            overall_score=overall_score,
            pacing_score=pacing_score,
            hook_density_score=hook_density_score,
            character_consistency_score=character_consistency_score,
            monetization_readiness_score=monetization_readiness_score,
            issues=issues,
            fixes=fixes,
        )
        growth_package = self._build_growth_package(payload)
        revision_plan = RevisionPlan(
            items=[
                RevisionItem(
                    priority=1 if index < 2 else 2,
                    issue=issue,
                    fix_direction=fixes[index],
                )
                for index, issue in enumerate(issues[: min(3, len(fixes))])
            ]
        )
        episode_scores = self._build_episode_scores(payload)
        return QAGrowthOutput(
            quality_report=quality_report,
            growth_package=growth_package,
            revision_plan=revision_plan,
            episode_scores=episode_scores,
            rule_trace=[],
        )

    def _collect_runtime_metrics(self, payload: QAGrowthInput) -> dict:
        rules = payload.resolved_rules
        total_episode_count = payload.season_plan.total_episodes
        first_five_cards = payload.episode_cards[:5]
        first_ten_cards = payload.episode_cards[:10]
        paywall_window_count = self._paywall_window_count(total_episode_count)
        paywall_window_cards = payload.episode_cards[:paywall_window_count]

        total_scenes = sum(len(script.scenes) for script in payload.episode_scripts)
        total_line_lengths = [
            len(dialogue.text)
            for script in payload.episode_scripts
            for scene in script.scenes
            for dialogue in scene.dialogue
        ]
        avg_dialogue_length = (
            sum(total_line_lengths) / len(total_line_lengths)
            if total_line_lengths
            else 0.0
        )
        exit_hook_rate = self._exit_hook_rate(payload)
        paywall_count_first_window = sum(
            1 for card in paywall_window_cards if card.paywall_candidate
        )
        required_paywall_count = self._required_paywall_candidate_count(
            payload,
            paywall_window_count,
        )
        early_payoff_ok = any("early_payoff" in card.planning_flags for card in first_five_cards)
        major_reversal_ok = any(
            "major_reversal" in card.planning_flags
            or "strong_reveal" in card.planning_flags
            or "relationship_escalation" in card.planning_flags
            for card in first_ten_cards
        )
        clip_high_ratio = sum(
            1 for card in payload.episode_cards if card.clip_potential == "high"
        ) / len(payload.episode_cards)
        hook_density_ratio = sum(
            1 for card in payload.episode_cards if card.cliffhanger
        ) / len(payload.episode_cards)
        average_scenes_per_ep = (
            total_scenes / len(payload.episode_scripts)
            if payload.episode_scripts
            else 0.0
        )
        observed_mid_climax_count = sum(
            1 for card in payload.episode_cards if "mid_climax" in card.planning_flags
        )
        observed_major_hook_count = sum(
            1 for card in payload.episode_cards if "major_hook" in card.planning_flags
        )
        required_mid_climax_count = self._required_mid_climax_count(
            rules.season_template_rule,
            total_episode_count,
        )
        required_major_hook_count = self._required_major_hook_count(
            rules.season_template_rule,
            total_episode_count,
        )
        return {
            "avg_dialogue_length": avg_dialogue_length,
            "average_scenes_per_ep": average_scenes_per_ep,
            "clip_high_ratio": clip_high_ratio,
            "early_payoff_ok": early_payoff_ok,
            "exit_hook_rate": exit_hook_rate,
            "hook_density_ratio": hook_density_ratio,
            "major_reversal_ok": major_reversal_ok,
            "observed_major_hook_count": observed_major_hook_count,
            "observed_mid_climax_count": observed_mid_climax_count,
            "paywall_count_first_window": paywall_count_first_window,
            "paywall_window_count": paywall_window_count,
            "required_major_hook_count": required_major_hook_count,
            "required_mid_climax_count": required_mid_climax_count,
            "required_paywall_count": required_paywall_count,
        }

    def _score_pacing(
        self,
        *,
        payload: QAGrowthInput,
        early_payoff_ok: bool,
        major_reversal_ok: bool,
        average_scenes_per_ep: float,
        observed_mid_climax_count: int,
        required_mid_climax_count: int,
    ) -> float:
        qa_thresholds = payload.resolved_rules.qa_thresholds.quality_thresholds
        score = 6.9
        if early_payoff_ok:
            score += 0.8
        if major_reversal_ok:
            score += 0.8
        if (
            qa_thresholds.scripts.min_scenes_per_ep
            <= average_scenes_per_ep
            <= qa_thresholds.scripts.max_scenes_per_ep
        ):
            score += 0.7
        if observed_mid_climax_count >= required_mid_climax_count:
            score += 0.8
        elif observed_mid_climax_count >= max(1, required_mid_climax_count - 1):
            score += 0.4
        return round(min(score, 9.8), 2)

    def _score_hook_density(
        self,
        *,
        payload: QAGrowthInput,
        hook_density_ratio: float,
        exit_hook_rate: float,
        clip_high_ratio: float,
        observed_major_hook_count: int,
        required_major_hook_count: int,
    ) -> float:
        score = 6.8
        if hook_density_ratio >= 0.95:
            score += 1.0
        if exit_hook_rate >= payload.resolved_rules.style_guide.scene_rules.exit_hook_rate_target:
            score += 0.9
        target_ratio = (
            payload.resolved_rules.season_template_rule.density_rules.min_high_clip_eps_ratio
            or 0.35
        )
        if clip_high_ratio >= target_ratio:
            score += 0.7
        if observed_major_hook_count >= required_major_hook_count:
            score += 0.6
        elif observed_major_hook_count >= max(1, required_major_hook_count - 1):
            score += 0.3
        return round(min(score, 9.8), 2)

    def _score_character_consistency(self, payload: QAGrowthInput) -> float:
        script_leads = {
            character
            for script in payload.episode_scripts
            for scene in script.scenes
            for character in scene.characters[:2]
        }
        score = 7.8
        if len(script_leads) <= 4:
            score += 0.6
        if any(
            "relationship_or_conflict_established" in script.writing_flags
            for script in payload.episode_scripts[:3]
        ):
            score += 0.6
        if any(
            "major_reversal_written" in script.writing_flags
            or "strong_reveal_written" in script.writing_flags
            for script in payload.episode_scripts
        ):
            score += 0.5
        return round(min(score, 9.7), 2)

    def _score_monetization(
        self,
        *,
        payload: QAGrowthInput,
        paywall_count_first_window: int,
        required_paywall_count: int,
        early_payoff_ok: bool,
        major_reversal_ok: bool,
    ) -> float:
        score = 7.1
        if paywall_count_first_window >= required_paywall_count:
            score += 1.0
        if early_payoff_ok:
            score += 0.7
        if major_reversal_ok:
            score += 0.7
        if payload.adaptation_strategy.monetization_beats:
            score += 0.6
        return round(min(score, 9.8), 2)

    def _build_issues_and_fixes(
        self,
        *,
        payload: QAGrowthInput,
        avg_dialogue_length: float,
        average_scenes_per_ep: float,
        exit_hook_rate: float,
        paywall_count_first_window: int,
        paywall_window_count: int,
        required_paywall_count: int,
        early_payoff_ok: bool,
        major_reversal_ok: bool,
        observed_mid_climax_count: int,
        required_mid_climax_count: int,
        observed_major_hook_count: int,
        required_major_hook_count: int,
        **_: dict,
    ) -> tuple[list[str], list[str]]:
        qa_thresholds = payload.resolved_rules.qa_thresholds.quality_thresholds
        issues: list[str] = []
        fixes: list[str] = []

        if not early_payoff_ok:
            issues.append("前 5 集的有效回报不够明确，观众容易只感到受压却没得到情绪释放。")
            fixes.append("把一次明显的打脸、护短或公开反转提前到第 3 集或第 5 集。")
        if not major_reversal_ok:
            issues.append("前 10 集缺少一次足够强的翻盘、揭露或关系升级。")
            fixes.append("在第 8 到第 10 集之间补一次更强的身份翻面或关系升级。")
        if paywall_count_first_window < required_paywall_count:
            issues.append(f"前 {paywall_window_count} 集的付费停点数量不够，转化抓手偏弱。")
            fixes.append("把付费前的紧急问题和付费后的局部兑现拉得更明确。")
        if observed_mid_climax_count < required_mid_climax_count:
            issues.append("中高潮密度低于当前节奏模板要求。")
            fixes.append("在每个节奏阶段都补一个更强的中高潮，优先做公开冲突。")
        if observed_major_hook_count < required_major_hook_count:
            issues.append("大钩子密度不够，撑不起当前集数规模。")
            fixes.append("让每个大阶段都收在身份、真相、惩罚或关系类大钩子上。")
        if avg_dialogue_length > qa_thresholds.scripts.max_avg_dialogue_length:
            issues.append("平均台词长度偏长，解释味太重。")
            fixes.append("继续压缩台词，让一句话同时承担态度、推进和情绪压力。")
        if (
            average_scenes_per_ep > qa_thresholds.scripts.max_scenes_per_ep
            or average_scenes_per_ep < qa_thresholds.scripts.min_scenes_per_ep
        ):
            issues.append("场次密度偏离当前短剧节奏要求。")
            fixes.append("把每集场次数拉回目标区间，优先保留 2 到 3 人的正面对撞场。")
        if exit_hook_rate < payload.resolved_rules.style_guide.scene_rules.exit_hook_rate_target:
            issues.append("场尾悬念密度不够，追下一场的冲动偏弱。")
            fixes.append("把每集最后一场和倒数第二场的追问再钉牢一些。")

        if not issues:
            issues.extend(
                [
                    "这一批内容已经通过基础规则检查，但回报类型还要继续轮换，避免观众疲劳。",
                    "当前钩子密度合格，但后段仍需要持续补强大钩子。",
                ]
            )
            fixes.extend(
                [
                    "每 5 集轮换一次主要回报类型，避免观众总看到同一种情绪释放。",
                    "在后续付费窗口里继续交替使用关系钩子和身份钩子。",
                ]
            )

        while len(fixes) < len(issues):
            fixes.append("继续收紧节奏、补强钩子，并让回报分布和当前规则保持一致。")
        return issues, fixes

    def _build_growth_package(self, payload: QAGrowthInput) -> GrowthPackage:
        subgenre = payload.resolved_rules.subgenre_rule
        repeated_tags = (subgenre.recommended_tags * 10)[:30]
        repeated_scripts = (payload.episode_scripts * 3)[:30]
        cover_titles = [
            f"{tag}｜第{script.episode_no}集：{script.closing_hook}"
            for tag, script in zip(repeated_tags, repeated_scripts, strict=False)
        ]
        clip_points = [
            f"第{script.episode_no}集切片点：{scene.action}"
            for script in payload.episode_scripts
            for scene in script.scenes[:1]
        ]
        standout_moments = [
            f"第{script.episode_no}集名场面：{script.scenes[-1].action}"
            for script in payload.episode_scripts[:10]
        ]
        recommended_episodes = sorted(
            {
                card.episode_no
                for card in payload.episode_cards
                if "major_reversal" in card.planning_flags
                or "strong_reveal" in card.planning_flags
                or "major_hook" in card.planning_flags
                or card.paywall_candidate
            }
        )[:8]
        tags = [
            *subgenre.recommended_tags[:4],
            self._display_subgenre(payload.resolved_rules.chosen_subgenre),
            self._display_audience(payload.resolved_rules.target_audience),
            "规则质检",
            "可切片",
        ]
        return GrowthPackage(
            cover_titles=cover_titles[:30],
            clip_points=clip_points[:10],
            tags=tags[:8],
            standout_moments=standout_moments[:10],
            recommended_episodes=recommended_episodes
            or self._fallback_recommended_episodes(payload.season_plan.total_episodes),
        )

    def _build_episode_scores(self, payload: QAGrowthInput) -> list[EpisodeScore]:
        scores: list[EpisodeScore] = []
        for script, card in zip(
            payload.episode_scripts,
            payload.episode_cards[: len(payload.episode_scripts)],
            strict=False,
        ):
            score = 7.8
            if "early_payoff" in card.planning_flags:
                score += 0.6
            if "major_reversal" in card.planning_flags or "strong_reveal" in card.planning_flags:
                score += 0.7
            if card.paywall_candidate:
                score += 0.4
            scores.append(
                EpisodeScore(
                    episode_no=script.episode_no,
                    score=round(min(score, 9.8), 2),
                    reason="已按当前规则检查节奏、钩子、回报强度和付费准备度。",
                )
            )
        return scores

    def _normalize_episode_scores(
        self,
        generated_scores: list[EpisodeScore],
        heuristic_scores: list[EpisodeScore],
    ) -> list[EpisodeScore]:
        generated_by_episode = {item.episode_no: item for item in generated_scores}
        normalized: list[EpisodeScore] = []
        for heuristic in heuristic_scores:
            normalized.append(generated_by_episode.get(heuristic.episode_no, heuristic))
        return normalized or heuristic_scores

    def _build_rule_trace(
        self,
        *,
        payload: QAGrowthInput,
        qa_source: str,
        avg_dialogue_length: float,
        exit_hook_rate: float,
        paywall_count_first_window: int,
        paywall_window_count: int,
        required_paywall_count: int,
        observed_mid_climax_count: int,
        required_mid_climax_count: int,
        observed_major_hook_count: int,
        required_major_hook_count: int,
        **_: dict,
    ) -> list[str]:
        qa_thresholds = payload.resolved_rules.qa_thresholds.quality_thresholds
        return [
            f"generation_mode={self.settings.qa_growth_generation_mode}",
            f"qa_source={qa_source}",
            f"subgenre={payload.resolved_rules.chosen_subgenre}",
            f"actual_episode_count={payload.season_plan.total_episodes}",
            f"season_template={payload.resolved_rules.season_template_id}",
            f"qa_threshold_max_dialogue={qa_thresholds.scripts.max_avg_dialogue_length}",
            f"qa_paywall_window={paywall_window_count}",
            f"qa_required_paywalls={required_paywall_count}",
            f"frontload_payoffs={', '.join(payload.resolved_rules.subgenre_rule.frontload_payoffs)}",
            f"avg_dialogue_length={avg_dialogue_length:.2f}",
            f"exit_hook_rate={exit_hook_rate:.2f}",
            f"paywall_count_first_window={paywall_count_first_window}",
            f"mid_climax={observed_mid_climax_count}/{required_mid_climax_count}",
            f"major_hook={observed_major_hook_count}/{required_major_hook_count}",
        ]

    def _paywall_window_count(self, total_episode_count: int) -> int:
        return max(1, ceil(total_episode_count * 0.3))

    def _required_paywall_candidate_count(
        self,
        payload: QAGrowthInput,
        paywall_window_count: int,
    ) -> int:
        base_requirement = (
            payload.resolved_rules.qa_thresholds.quality_thresholds.episode_plan.min_paywall_candidates_first_30_eps
        )
        return max(1, ceil(paywall_window_count * (base_requirement / 30)))

    def _required_mid_climax_count(
        self,
        season_template_rule: SeasonTemplateRule,
        total_episode_count: int,
    ) -> int:
        density = season_template_rule.density_rules
        if density.min_mid_climax_per_5_eps is not None:
            return max(1, ceil(total_episode_count / 5) * density.min_mid_climax_per_5_eps)
        if density.min_mid_climax_per_4_eps is not None:
            return max(1, ceil(total_episode_count / 4) * density.min_mid_climax_per_4_eps)
        return 1

    def _required_major_hook_count(
        self,
        season_template_rule: SeasonTemplateRule,
        total_episode_count: int,
    ) -> int:
        density = season_template_rule.density_rules
        if density.min_major_hook_per_10_eps is not None:
            return max(1, ceil(total_episode_count / 10) * density.min_major_hook_per_10_eps)
        if density.min_major_hook_per_8_eps is not None:
            return max(1, ceil(total_episode_count / 8) * density.min_major_hook_per_8_eps)
        return 1

    def _fallback_recommended_episodes(self, total_episode_count: int) -> list[int]:
        points = {1, min(5, total_episode_count), min(10, total_episode_count), total_episode_count}
        return sorted(points)

    @staticmethod
    def _exit_hook_rate(payload: QAGrowthInput) -> float:
        scenes = [scene for script in payload.episode_scripts for scene in script.scenes]
        if not scenes:
            return 0.0
        return sum(1 for scene in scenes if scene.exit_hook) / len(scenes)

    @staticmethod
    def _pick_score(value: float, fallback: float) -> float:
        return value if value > 0 else fallback

    @staticmethod
    def _display_subgenre(value: str) -> str:
        return {
            "urban_reverse": "现言逆袭",
            "urban_sweet": "现言甜宠",
            "family_ethics": "家庭伦理",
            "female_awakening": "女性觉醒",
            "high_concept_romance": "高概念爱情",
            "rural_local_life": "乡土生活",
            "quality_male_intrigue": "精品男频",
        }.get(value, value)

    @staticmethod
    def _display_audience(value: str) -> str:
        return {
            "female_18_34": "女性 18-34 核心受众",
            "urban_young_mixed": "年轻都市混合受众",
            "family_midlife_40_59": "家庭中年受众",
            "silver_60_plus": "银发受众",
            "male_quality_segment": "男频品质受众",
        }.get(value, value)
