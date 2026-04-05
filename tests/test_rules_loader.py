from __future__ import annotations

from services.rules_loader import RulesLoader


def test_rules_loader_returns_validated_bundle(temp_env):
    bundle = RulesLoader().load_bundle()

    assert bundle.subgenres.default_market == "cn_micro_drama"
    assert bundle.subgenres.default_format == "vertical_commercial_short_drama"
    assert any(rule.id == "urban_sweet" for rule in bundle.subgenres.subgenres)
    assert any(rule.id == "slap_face" for rule in bundle.payoff_taxonomy.payoff_types)
    assert "female_lead" in bundle.character_functions.roles
    assert "season_40_ep" in bundle.season_templates.templates
    assert "season_60_ep" in bundle.season_templates.templates
    assert "season_80_ep" in bundle.season_templates.templates
    assert "season_100_ep" in bundle.season_templates.templates
    assert bundle.style_guide.dialogue_rules.max_avg_chars_per_line == 18
    assert bundle.qa_thresholds.quality_thresholds.episode_plan.preferred_episode_count == 100
    assert bundle.project_evaluation.version == "2026-04-v1"
