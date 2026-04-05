from __future__ import annotations

from schemas.business_rules import RulesResolutionInput
from services.rules_loader import RulesLoader
from services.rules_resolver import RulesResolver


def test_rules_resolver_uses_explicit_subgenre_and_target_length(temp_env):
    bundle = RulesLoader().load_bundle()
    resolved = RulesResolver().resolve(
        bundle,
        RulesResolutionInput(
            target_length=80,
            requested_target_length=80,
            planning_mode="manual",
            chosen_subgenre="family_ethics",
            target_audience="family_midlife_40_59",
            genre_candidates=[],
        ),
    )

    assert resolved.chosen_subgenre == "family_ethics"
    assert resolved.chosen_subgenre_source == "explicit"
    assert resolved.target_audience == "family_midlife_40_59"
    assert resolved.season_template_id == "season_80_ep"
    assert resolved.planning_mode == "manual"
    assert resolved.project_evaluation.version == "2026-04-v1"


def test_rules_resolver_matches_novel_genre_candidates_before_default(temp_env):
    bundle = RulesLoader().load_bundle()
    resolved = RulesResolver().resolve(
        bundle,
        RulesResolutionInput(
            target_length=100,
            requested_target_length="auto",
            planning_mode="auto",
            chosen_subgenre=None,
            target_audience=None,
            genre_candidates=["先婚后爱"],
        ),
    )

    assert resolved.chosen_subgenre == "urban_sweet"
    assert resolved.chosen_subgenre_source == "genre_candidate_match"
    assert resolved.target_audience == "female_18_34"


def test_rules_resolver_falls_back_to_default_subgenre(temp_env):
    bundle = RulesLoader().load_bundle()
    resolved = RulesResolver().resolve(
        bundle,
        RulesResolutionInput(
            target_length=100,
            requested_target_length="auto",
            planning_mode="auto",
            chosen_subgenre=None,
            target_audience=None,
            genre_candidates=["未匹配题材"],
        ),
    )

    assert resolved.chosen_subgenre == "urban_sweet"
    assert resolved.chosen_subgenre_source == "default"


def test_rules_resolver_selects_40_episode_template(temp_env):
    bundle = RulesLoader().load_bundle()
    resolved = RulesResolver().resolve(
        bundle,
        RulesResolutionInput(
            target_length=40,
            requested_target_length="auto",
            planning_mode="auto",
            chosen_subgenre=None,
            target_audience=None,
            genre_candidates=[],
        ),
    )

    assert resolved.season_template_id == "season_40_ep"
