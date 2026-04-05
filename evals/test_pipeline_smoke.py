from __future__ import annotations

from agents.orchestrator import PipelineOrchestrator
from evals.graders import average_dialogue_length, cliffhanger_uniqueness_ratio, exit_hook_rate, has_enough_growth_titles, has_full_episode_plan, has_full_script_batch
from schemas.common import NodeName
from schemas.evaluation import ProjectEvaluationOutput
from schemas.qa import QAGrowthOutput
from schemas.script import ScriptWriterOutput
from schemas.season import EpisodePlannerOutput
from services.persistence import PersistenceService
from services.storage import LocalStorage
from services.tracing import new_novel_id


def test_full_pipeline_smoke(temp_env, sample_file_path):
    persistence = PersistenceService()
    storage = LocalStorage()

    novel_id = new_novel_id()
    stored_path = storage.save_upload(
        novel_id=novel_id,
        filename=sample_file_path.name,
        content=sample_file_path.read_bytes(),
    )
    persistence.register_novel_source(
        novel_id=novel_id,
        filename=sample_file_path.name,
        stored_path=str(stored_path),
        source_format="txt",
    )

    orchestrator = PipelineOrchestrator(persistence=persistence, storage=storage)
    snapshot = orchestrator.start_run(novel_id=novel_id, target_length=100, generate_scripts=True)

    assert snapshot["run"].status == "completed"
    assert any(item.artifact_name == "resolved_business_rules.json" for item in snapshot["outputs"])
    assert any(item.artifact_name == "project_evaluator.json" for item in snapshot["outputs"])
    assert any(item.artifact_name == "initial_global_story_control.json" for item in snapshot["outputs"])
    assert any(item.artifact_name == "chapter_chunk_index.json" for item in snapshot["outputs"])
    assert any(item.artifact_name == "chunk_extractions.json" for item in snapshot["outputs"])
    assert any(item.artifact_name == "global_story_control.json" for item in snapshot["outputs"])
    assert any(item.artifact_name == "character_bible.json" for item in snapshot["outputs"])
    assert any(item.artifact_name == "plot_timeline.json" for item in snapshot["outputs"])
    assert any(item.artifact_name == "full_text_readiness_report.json" for item in snapshot["outputs"])
    assert any(item.artifact_name == "script_batch_context_01_10.json" for item in snapshot["outputs"])
    episode_output = orchestrator._load_output(
        snapshot["run"].run_id,
        NodeName.episode_planner,
        EpisodePlannerOutput,
    )
    script_output = orchestrator._load_output(
        snapshot["run"].run_id,
        NodeName.script_writer,
        ScriptWriterOutput,
    )
    qa_output = orchestrator._load_output(
        snapshot["run"].run_id,
        NodeName.qa_growth,
        QAGrowthOutput,
    )
    project_evaluation_output = orchestrator._load_output(
        snapshot["run"].run_id,
        NodeName.project_evaluator,
        ProjectEvaluationOutput,
    )
    global_story_control_artifact = persistence.get_artifact(snapshot["run"].run_id, "global_story_control.json")
    resolved_rules_artifact = persistence.get_artifact(snapshot["run"].run_id, "resolved_business_rules.json")

    assert 0 <= project_evaluation_output.adaptation_fit_score <= 100
    assert 0 <= project_evaluation_output.hit_potential_score <= 100
    assert project_evaluation_output.recommended_subgenre
    assert project_evaluation_output.recommended_episode_count in {40, 60, 80, 100}
    assert global_story_control_artifact.content["global_story_map"]
    assert global_story_control_artifact.content["character_bible"]
    assert global_story_control_artifact.content["secret_reveal_table"]
    assert has_full_episode_plan(episode_output)
    assert has_full_script_batch(script_output)
    assert cliffhanger_uniqueness_ratio(episode_output) > 0.5
    assert average_dialogue_length(script_output) <= 20
    assert exit_hook_rate(script_output) >= 0.7
    assert has_enough_growth_titles(qa_output)
    assert resolved_rules_artifact.content
    assert episode_output.rule_trace
    assert any("early_payoff" in card.planning_flags for card in episode_output.episode_cards[:5])
    assert any(
        "major_reversal" in card.planning_flags or "strong_reveal" in card.planning_flags
        for card in episode_output.episode_cards[:10]
    )
    assert any(card.paywall_candidate for card in episode_output.episode_cards[:30])
    assert script_output.rule_trace
    assert any("payoff_landed" in script.writing_flags for script in script_output.episode_scripts[:5])
    assert qa_output.quality_report.overall_score > 0
    assert qa_output.quality_report.pacing_score > 0
    assert qa_output.quality_report.hook_density_score > 0
    assert qa_output.quality_report.monetization_readiness_score > 0
    assert qa_output.quality_report.issues
    assert qa_output.quality_report.fixes
    assert len(qa_output.growth_package.cover_titles) >= 30
    assert qa_output.rule_trace
