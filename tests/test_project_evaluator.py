from __future__ import annotations

from agents.ip_decomposer import IPDecomposerAgent
from agents.novel_ingest import NovelIngestAgent
from agents.project_evaluator import ProjectEvaluatorAgent
from schemas.business_rules import RulesResolutionInput
from schemas.evaluation import HardGateCheckResult, HardGateResult, ProjectEvaluationInput
from schemas.ip import IPDecompositionInput
from schemas.novel import NovelIngestInput
from services.rules_loader import RulesLoader
from services.rules_resolver import RulesResolver


def test_project_evaluator_scores_sample_novel(temp_env, sample_file_path):
    ingest_output = NovelIngestAgent().run(
        NovelIngestInput(novel_id="novel_eval", source_files=[str(sample_file_path)])
    )
    ip_output = IPDecomposerAgent().run(
        IPDecompositionInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
        )
    )
    resolved_rules = RulesResolver().resolve(
        RulesLoader().load_bundle(),
        RulesResolutionInput(
            target_length=100,
            requested_target_length="auto",
            planning_mode="auto",
            chosen_subgenre=None,
            target_audience=None,
            genre_candidates=ingest_output.manifest.genre_candidates,
        ),
    )
    output = ProjectEvaluatorAgent().run(
        ProjectEvaluationInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
            ip_output=ip_output,
            resolved_rules=resolved_rules,
        )
    )

    assert output.hard_gate_result.checks
    assert 0 <= output.adaptation_fit_score <= 100
    assert 0 <= output.hit_potential_score <= 100
    assert output.recommendation
    assert output.recommended_subgenre
    assert output.recommended_episode_count in {40, 60, 80, 100}
    assert output.episode_count_candidates
    assert output.episode_count_reasoning
    assert 0 <= output.story_scope_score <= 10
    assert 0 <= output.payoff_density_score <= 10
    assert 0 <= output.complexity_score <= 10
    assert 0 <= output.sustainable_hook_score <= 10
    assert output.mainline_count >= 1
    assert output.sideline_count >= 0
    assert output.high_value_event_count >= 0
    assert 0 <= output.padding_risk_score <= 10
    assert output.go_no_go in {"go", "conditional_go", "no_go"}
    assert output.strengths
    assert output.risks or output.hard_gate_result.passed
    assert output.afs_breakdown
    assert output.hps_breakdown
    assert output.rule_trace


def test_project_evaluator_go_no_go_thresholds(temp_env):
    bundle = RulesLoader().load_bundle()
    agent = ProjectEvaluatorAgent()
    rules = bundle.project_evaluation

    failed_gate = HardGateResult(
        passed=False,
        checks=[
            HardGateCheckResult(
                gate_id="min_hook_candidates",
                label="min hook candidates",
                metric="hook_candidate_count",
                passed=False,
                actual_value=1.0,
                min_value=2.0,
                max_value=None,
                description="not enough hooks",
            )
        ],
        failed_gate_ids=["min_hook_candidates"],
    )
    passed_gate = HardGateResult(
        passed=True,
        checks=[
            HardGateCheckResult(
                gate_id="min_hook_candidates",
                label="min hook candidates",
                metric="hook_candidate_count",
                passed=True,
                actual_value=3.0,
                min_value=2.0,
                max_value=None,
                description="enough hooks",
            )
        ],
        failed_gate_ids=[],
    )

    assert agent._determine_go_no_go(rules, failed_gate, 90, 90) == "no_go"
    assert agent._determine_go_no_go(rules, passed_gate, 85, 82) == "go"
    assert agent._determine_go_no_go(rules, passed_gate, 60, 58) == "conditional_go"
    assert agent._determine_go_no_go(rules, passed_gate, 50, 52) == "no_go"
