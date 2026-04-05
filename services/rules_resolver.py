from __future__ import annotations

from config import Settings, get_settings
from schemas.business_rules import (
    AudienceSegmentRule,
    BusinessRulesBundle,
    ResolvedBusinessRules,
    RulesResolutionInput,
    SeasonTemplateRule,
    SubgenreRule,
)
from schemas.common import ALLOWED_EPISODE_COUNTS


class RulesResolver:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def resolve(self, bundle: BusinessRulesBundle, payload: RulesResolutionInput) -> ResolvedBusinessRules:
        subgenre_rule, subgenre_source = self._select_subgenre(bundle, payload)
        audience_rule, audience_source = self._select_target_audience(bundle, payload, subgenre_rule)
        season_template_id, season_template_rule = self._select_season_template(bundle, payload.target_length)

        notes = [
            f"planning_mode={payload.planning_mode}",
            f"requested_target_length={payload.requested_target_length}",
            f"effective_target_length={payload.target_length}",
            f"subgenre={subgenre_rule.id} ({subgenre_source})",
            f"target_audience={audience_rule.id if audience_rule else 'none'} ({audience_source})",
            f"season_template={season_template_id}",
        ]

        return ResolvedBusinessRules(
            target_length=payload.target_length,
            requested_target_length=str(payload.requested_target_length),
            planning_mode=payload.planning_mode,
            effective_target_length=payload.target_length,
            chosen_subgenre=subgenre_rule.id,
            chosen_subgenre_source=subgenre_source,
            target_audience=audience_rule.id if audience_rule else "",
            target_audience_source=audience_source,
            season_template_id=season_template_id,
            default_market=bundle.subgenres.default_market,
            default_format=bundle.subgenres.default_format,
            genre_candidates_considered=payload.genre_candidates,
            resolution_notes=notes,
            rules_version_map={
                "subgenres": bundle.subgenres.version,
                "payoff_taxonomy": bundle.payoff_taxonomy.version,
                "character_functions": bundle.character_functions.version,
                "season_templates": bundle.season_templates.version,
                "style_guide": bundle.style_guide.version,
                "qa_thresholds": bundle.qa_thresholds.version,
                "project_evaluation": bundle.project_evaluation.version,
            },
            subgenre_rule=subgenre_rule,
            target_audience_rule=audience_rule,
            season_template_rule=season_template_rule,
            payoff_taxonomy=bundle.payoff_taxonomy,
            character_functions=bundle.character_functions,
            style_guide=bundle.style_guide,
            qa_thresholds=bundle.qa_thresholds,
            project_evaluation=bundle.project_evaluation,
        )

    def _select_subgenre(
        self,
        bundle: BusinessRulesBundle,
        payload: RulesResolutionInput,
    ) -> tuple[SubgenreRule, str]:
        subgenre_by_id = {rule.id: rule for rule in bundle.subgenres.subgenres}

        if payload.chosen_subgenre:
            selected = subgenre_by_id.get(payload.chosen_subgenre)
            if selected is None:
                raise ValueError(f"Unknown chosen_subgenre: {payload.chosen_subgenre}")
            return selected, "explicit"

        for genre_candidate in payload.genre_candidates:
            candidate_key = self._normalize(genre_candidate)
            for rule in bundle.subgenres.subgenres:
                if candidate_key == self._normalize(rule.id):
                    return rule, "genre_candidate_match"
                if any(candidate_key == self._normalize(tag) for tag in rule.recommended_tags):
                    return rule, "genre_candidate_match"

        default_rule = subgenre_by_id.get("urban_sweet") or bundle.subgenres.subgenres[0]
        return default_rule, "default"

    def _select_target_audience(
        self,
        bundle: BusinessRulesBundle,
        payload: RulesResolutionInput,
        subgenre_rule: SubgenreRule,
    ) -> tuple[AudienceSegmentRule | None, str]:
        audiences = {segment.id: segment for segment in bundle.subgenres.audience_segments}

        if payload.target_audience:
            selected = audiences.get(payload.target_audience)
            if selected is None:
                raise ValueError(f"Unknown target_audience: {payload.target_audience}")
            return selected, "explicit"

        for audience_id in subgenre_rule.audience_fit:
            selected = audiences.get(audience_id)
            if selected is not None:
                return selected, "subgenre_default"

        first_audience = next(iter(audiences.values()), None)
        return first_audience, "bundle_default"

    def _select_season_template(
        self,
        bundle: BusinessRulesBundle,
        target_length: int,
    ) -> tuple[str, SeasonTemplateRule]:
        templates = bundle.season_templates.templates
        count_to_id = {
            template.target_episode_count: template_id
            for template_id, template in templates.items()
        }
        if target_length in count_to_id:
            template_id = count_to_id[target_length]
            return template_id, templates[template_id]

        closest_count = min(count_to_id or {count: "" for count in ALLOWED_EPISODE_COUNTS}, key=lambda count: abs(count - target_length))
        template_id = count_to_id.get(closest_count, bundle.season_templates.default_template)
        return template_id, templates[template_id]

    @staticmethod
    def _normalize(value: str) -> str:
        return value.strip().lower().replace("-", "_").replace(" ", "")
