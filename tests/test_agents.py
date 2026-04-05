from __future__ import annotations

from pathlib import Path

import pytest

from agents.commercial_adapter import CommercialAdapterAgent
from agents.episode_planner import EpisodePlannerAgent
from agents.ip_decomposer import IPDecomposerAgent
from agents.novel_ingest import NovelIngestAgent
from agents.project_evaluator import ProjectEvaluatorAgent
from agents.qa_growth import QAGrowthAgent
from agents.script_writer import ScriptWriterAgent
from agents.story_sanitizer import StorySanitizerAgent
from config import Settings
from evals.graders import average_dialogue_length
from schemas.adaptation import AdaptationStrategy, CommercialAdapterInput
from schemas.business_rules import RulesResolutionInput
from schemas.common import TokenUsage
from schemas.control import StorySanitizerInput, StorySanitizerOutput
from schemas.evaluation import ProjectEvaluationInput, ProjectEvaluationOutput
from schemas.ip import IPChunkExtraction, IPDecompositionInput, IPDecompositionOutput
from schemas.novel import NovelIngestInput
from schemas.qa import QAGrowthInput, QAGrowthOutput
from schemas.script import EpisodeScript, ScriptWriterInput, ScriptWriterOutput, StyleGuide
from schemas.season import EpisodeCard, EpisodePlannerInput, EpisodePlannerOutput, SeasonPlan
from services.rules_loader import RulesLoader
from services.rules_resolver import RulesResolver
from services.prompt_service import PromptService
from services.openai_client import ModelCallRecord
from services.story_control import StoryControlService
from services.story_sanitizer import StorySanitizerService


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _resolve_initial_rules(ingest_output, *, target_length: int, requested_target_length, planning_mode: str):
    return RulesResolver().resolve(
        RulesLoader().load_bundle(),
        RulesResolutionInput(
            target_length=target_length,
            requested_target_length=requested_target_length,
            planning_mode=planning_mode,
            chosen_subgenre=None,
            target_audience=None,
            genre_candidates=ingest_output.manifest.genre_candidates,
        ),
    )


def _resolve_final_rules(ingest_output, *, target_length: int, requested_target_length, planning_mode: str, subgenre: str, audience: str | None):
    return RulesResolver().resolve(
        RulesLoader().load_bundle(),
        RulesResolutionInput(
            target_length=target_length,
            requested_target_length=requested_target_length,
            planning_mode=planning_mode,
            chosen_subgenre=subgenre,
            target_audience=audience,
            genre_candidates=ingest_output.manifest.genre_candidates,
        ),
    )


def _build_story_control_contexts(ingest_output, ip_output, *, effective_episode_count: int):
    service = StoryControlService()
    initial_control = service.build_initial_global_control(
        manifest=ingest_output.manifest,
        chapter_list=ingest_output.chapter_list,
    )
    chunk_index = service.build_chapter_chunk_index(ingest_output.chapter_list)
    chunk_bundle = service.extract_chunk_updates(
        chunk_index=chunk_index,
        chapter_list=ingest_output.chapter_list,
        ip_output=ip_output,
    )
    global_control = service.merge_global_control(
        initial_control=initial_control,
        manifest=ingest_output.manifest,
        ip_output=ip_output,
        chunk_index=chunk_index,
        chunk_bundle=chunk_bundle,
        effective_episode_count=effective_episode_count,
    )
    return chunk_index, chunk_bundle, global_control


def _build_script_batch_context(global_control, chunk_bundle, episode_cards, *, effective_episode_count: int):
    return StoryControlService().build_script_batch_context(
        global_control=global_control,
        chunk_bundle=chunk_bundle,
        episode_start=episode_cards[0].episode_no,
        episode_end=episode_cards[-1].episode_no,
        effective_episode_count=effective_episode_count,
    )


def _sanitize_control_bundle(global_control, character_bible, plot_timeline, readiness_report):
    sanitized = StorySanitizerService().sanitize(
        StorySanitizerInput(
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
        )
    )
    return (
        sanitized.sanitized_story_control,
        sanitized.sanitized_character_bible,
        sanitized.sanitized_plot_timeline,
        sanitized,
    )


def _build_full_text_artifacts(ingest_output, ip_output, *, effective_episode_count: int):
    service = StoryControlService()
    chunk_index, chunk_bundle, global_control = _build_story_control_contexts(
        ingest_output,
        ip_output,
        effective_episode_count=effective_episode_count,
    )
    character_bible = service.build_character_bible_artifact(global_control=global_control)
    plot_timeline = service.build_plot_timeline_artifact(
        manifest=ingest_output.manifest,
        ip_output=ip_output,
        global_control=global_control,
    )
    readiness_report = service.build_full_text_readiness_report(
        manifest=ingest_output.manifest,
        ip_output=ip_output,
        chunk_index=chunk_index,
        chunk_bundle=chunk_bundle,
        global_control=global_control,
    )
    sanitized_output = StorySanitizerService().sanitize(
        StorySanitizerInput(
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
        )
    )
    return (
        chunk_index,
        chunk_bundle,
        sanitized_output.sanitized_story_control,
        sanitized_output.sanitized_character_bible,
        sanitized_output.sanitized_plot_timeline,
        readiness_report,
    )


def test_agent_runtime_prompt_prepends_shared_constraints(temp_env):
    settings = Settings()
    settings.ensure_directories()
    agent = CommercialAdapterAgent(settings)
    prompt_service = PromptService(settings)

    runtime_prompt = agent.load_prompt()
    shared_prompt = prompt_service.get_prompt("_shared_constraints").content.strip()
    agent_prompt = prompt_service.get_prompt("commercial_adapter").content.strip()

    assert runtime_prompt.startswith(shared_prompt)
    assert agent_prompt in runtime_prompt
    assert runtime_prompt.index(agent_prompt) > runtime_prompt.index(shared_prompt)


def test_agents_generate_core_outputs(temp_env, sample_file_path):
    ingest_agent = NovelIngestAgent()
    ingest_output = ingest_agent.run(
        NovelIngestInput(novel_id="novel_test", source_files=[str(sample_file_path)])
    )
    assert ingest_output.manifest.total_chapters == 5

    ip_output = IPDecomposerAgent().run(
        IPDecompositionInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
        )
    )
    assert len(ip_output.character_roster.characters) >= 2

    initial_rules = _resolve_initial_rules(
        ingest_output,
        target_length=100,
        requested_target_length=100,
        planning_mode="manual",
    )
    (
        chunk_index,
        chunk_bundle,
        global_control,
        character_bible,
        plot_timeline,
        readiness_report,
    ) = _build_full_text_artifacts(
        ingest_output,
        ip_output,
        effective_episode_count=100,
    )
    project_evaluation = ProjectEvaluatorAgent().run(
        ProjectEvaluationInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
            ip_output=ip_output,
            resolved_rules=initial_rules,
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
        )
    )
    assert project_evaluation.hard_gate_result.checks
    assert 0 <= project_evaluation.adaptation_fit_score <= 100
    assert 0 <= project_evaluation.hit_potential_score <= 100
    assert project_evaluation.recommended_subgenre
    assert project_evaluation.recommended_episode_count in {40, 60, 80, 100}
    assert project_evaluation.episode_count_candidates
    assert project_evaluation.episode_count_reasoning
    assert project_evaluation.go_no_go in {"go", "conditional_go", "no_go"}
    assert project_evaluation.rule_trace
    assert project_evaluation.go_no_go != "no_go"

    final_rules = _resolve_final_rules(
        ingest_output,
        target_length=100,
        requested_target_length=100,
        planning_mode="manual",
        subgenre=project_evaluation.recommended_subgenre,
        audience=initial_rules.target_audience or None,
    )
    adaptation_output = CommercialAdapterAgent().run(
        CommercialAdapterInput(
            manifest=ingest_output.manifest,
            ip_output=ip_output,
            resolved_rules=final_rules,
            project_evaluation=project_evaluation,
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
        )
    )
    assert adaptation_output.adaptation_strategy.project_logline
    assert adaptation_output.adaptation_strategy.short_drama_subgenre == final_rules.chosen_subgenre
    assert adaptation_output.adaptation_strategy.frontloaded_payoffs
    assert adaptation_output.adaptation_strategy.monetization_beats
    assert adaptation_output.episode_count_plan.recommended_episode_count == project_evaluation.recommended_episode_count
    assert adaptation_output.episode_count_plan.episode_count_candidates
    assert adaptation_output.episode_count_plan.episode_count_reasoning
    assert adaptation_output.project_evaluation_summary.go_no_go == project_evaluation.go_no_go
    assert adaptation_output.project_evaluation_summary.recommended_episode_count == project_evaluation.recommended_episode_count
    assert adaptation_output.project_evaluation_summary.episode_count_reasoning == project_evaluation.episode_count_reasoning
    assert adaptation_output.rule_trace

    episode_output = EpisodePlannerAgent().run(
        EpisodePlannerInput(
            adaptation_strategy=adaptation_output.adaptation_strategy,
            character_function_map=adaptation_output.character_function_map,
            revenue_beat_plan=adaptation_output.revenue_beat_plan,
            resolved_rules=final_rules,
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
            target_length=100,
        )
    )
    assert len(episode_output.episode_cards) == 100
    assert episode_output.rule_trace
    assert any("early_payoff" in card.planning_flags for card in episode_output.episode_cards[:5])
    assert any(
        "major_reversal" in card.planning_flags or "strong_reveal" in card.planning_flags
        for card in episode_output.episode_cards[:10]
    )
    assert any(card.paywall_candidate for card in episode_output.episode_cards[:30])

    script_batch_context = _build_script_batch_context(
        global_control,
        chunk_bundle,
        episode_output.episode_cards[:10],
        effective_episode_count=100,
    )
    script_output = ScriptWriterAgent().run(
        ScriptWriterInput(
            episode_cards=episode_output.episode_cards[:10],
            adaptation_strategy=adaptation_output.adaptation_strategy,
            character_function_map=adaptation_output.character_function_map,
            style_guide=StyleGuide(
                tone=" / ".join(
                    final_rules.style_guide.tone_by_subgenre[final_rules.chosen_subgenre].tone
                ),
                dialogue_rules=[
                    f"平均每句不超过 {final_rules.style_guide.dialogue_rules.max_avg_chars_per_line} 字",
                    *final_rules.style_guide.dialogue_rules.prefer[:2],
                ],
                pacing_rules=["快节奏", "强钩子", "信息新增"],
                source_refs=adaptation_output.adaptation_strategy.source_refs,
            ),
            resolved_rules=final_rules,
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
            script_batch_context=script_batch_context,
        )
    )
    assert len(script_output.episode_scripts) == 10
    assert script_output.rule_trace
    assert all(script.scenes for script in script_output.episode_scripts)
    assert all(scene.time_of_day for script in script_output.episode_scripts for scene in script.scenes)
    assert all(scene.weather for script in script_output.episode_scripts for scene in script.scenes)
    assert all("首批剧本写作" not in scene.action for script in script_output.episode_scripts for scene in script.scenes)
    assert all("围绕“" not in scene.action for script in script_output.episode_scripts for scene in script.scenes)
    assert average_dialogue_length(script_output) <= 18
    total_scenes = sum(len(script.scenes) for script in script_output.episode_scripts)
    exit_hooks = sum(1 for script in script_output.episode_scripts for scene in script.scenes if scene.exit_hook)
    assert exit_hooks / total_scenes >= 0.7
    assert any("payoff_landed" in script.writing_flags for script in script_output.episode_scripts[:5])

    qa_output = QAGrowthAgent().run(
        QAGrowthInput(
            season_plan=episode_output.season_plan,
            episode_cards=episode_output.episode_cards,
            episode_scripts=script_output.episode_scripts,
            adaptation_strategy=adaptation_output.adaptation_strategy,
            resolved_rules=final_rules,
        )
    )
    assert qa_output.quality_report.overall_score > 0
    assert qa_output.quality_report.pacing_score > 0
    assert qa_output.quality_report.hook_density_score > 0
    assert qa_output.quality_report.monetization_readiness_score > 0
    assert qa_output.quality_report.issues
    assert qa_output.quality_report.fixes
    assert len(qa_output.growth_package.cover_titles) >= 30
    assert qa_output.growth_package.recommended_episodes
    assert qa_output.rule_trace


def test_episode_planner_uses_recommended_episode_count_in_auto_mode(temp_env, sample_file_path):
    ingest_output = NovelIngestAgent().run(
        NovelIngestInput(novel_id="novel_auto", source_files=[str(sample_file_path)])
    )
    ip_output = IPDecomposerAgent().run(
        IPDecompositionInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
        )
    )
    initial_rules = _resolve_initial_rules(
        ingest_output,
        target_length=100,
        requested_target_length="auto",
        planning_mode="auto",
    )
    (
        chunk_index,
        chunk_bundle,
        global_control,
        character_bible,
        plot_timeline,
        readiness_report,
    ) = _build_full_text_artifacts(
        ingest_output,
        ip_output,
        effective_episode_count=60,
    )
    project_evaluation = ProjectEvaluatorAgent().run(
        ProjectEvaluationInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
            ip_output=ip_output,
            resolved_rules=initial_rules,
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
        )
    )
    recommended_count = project_evaluation.recommended_episode_count
    final_rules = _resolve_final_rules(
        ingest_output,
        target_length=recommended_count,
        requested_target_length="auto",
        planning_mode="auto",
        subgenre=project_evaluation.recommended_subgenre,
        audience=initial_rules.target_audience or None,
    )
    chunk_index, chunk_bundle, raw_global_control = _build_story_control_contexts(
        ingest_output,
        ip_output,
        effective_episode_count=recommended_count,
    )
    character_bible = StoryControlService().build_character_bible_artifact(global_control=raw_global_control)
    plot_timeline = StoryControlService().build_plot_timeline_artifact(
        manifest=ingest_output.manifest,
        ip_output=ip_output,
        global_control=raw_global_control,
    )
    readiness_report = StoryControlService().build_full_text_readiness_report(
        manifest=ingest_output.manifest,
        ip_output=ip_output,
        chunk_index=chunk_index,
        chunk_bundle=chunk_bundle,
        global_control=raw_global_control,
    )
    global_control, _, _, _ = _sanitize_control_bundle(
        raw_global_control,
        character_bible,
        plot_timeline,
        readiness_report,
    )
    adaptation_output = CommercialAdapterAgent().run(
        CommercialAdapterInput(
            manifest=ingest_output.manifest,
            ip_output=ip_output,
            resolved_rules=final_rules,
            project_evaluation=project_evaluation,
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
        )
    )
    episode_output = EpisodePlannerAgent().run(
        EpisodePlannerInput(
            adaptation_strategy=adaptation_output.adaptation_strategy,
            character_function_map=adaptation_output.character_function_map,
            revenue_beat_plan=adaptation_output.revenue_beat_plan,
            resolved_rules=final_rules,
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
            target_length=recommended_count,
        )
    )

    assert recommended_count in {40, 60, 80, 100}
    assert len(episode_output.episode_cards) == recommended_count
    assert episode_output.season_plan.total_episodes == recommended_count


def test_ip_decomposer_covers_entire_large_novel(temp_env):
    large_sample_path = PROJECT_ROOT / "data" / "samples" / "urban_sweet" / "被退婚后玄学小祖宗闪婚绝命财阀(1).txt"
    ingest_output = NovelIngestAgent().run(
        NovelIngestInput(novel_id="novel_large_fullbook", source_files=[str(large_sample_path)])
    )
    ip_output = IPDecomposerAgent().run(
        IPDecompositionInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
        )
    )
    service = StoryControlService()
    initial_control = service.build_initial_global_control(
        manifest=ingest_output.manifest,
        chapter_list=ingest_output.chapter_list,
    )
    chunk_index = service.build_chapter_chunk_index(ingest_output.chapter_list)
    chunk_bundle = service.extract_chunk_updates(
        chunk_index=chunk_index,
        chapter_list=ingest_output.chapter_list,
        ip_output=ip_output,
    )
    global_control = service.merge_global_control(
        initial_control=initial_control,
        manifest=ingest_output.manifest,
        ip_output=ip_output,
        chunk_index=chunk_index,
        chunk_bundle=chunk_bundle,
        effective_episode_count=60,
    )
    character_bible = service.build_character_bible_artifact(global_control=global_control)
    plot_timeline = service.build_plot_timeline_artifact(
        manifest=ingest_output.manifest,
        ip_output=ip_output,
        global_control=global_control,
    )
    readiness_report = service.build_full_text_readiness_report(
        manifest=ingest_output.manifest,
        ip_output=ip_output,
        chunk_index=chunk_index,
        chunk_bundle=chunk_bundle,
        global_control=global_control,
    )

    assert ingest_output.manifest.total_chapters == 89
    assert ip_output.chunk_count == len(chunk_index.chunks)
    assert len(chunk_bundle.extractions) == len(chunk_index.chunks)
    assert ip_output.covered_chapter_count == ingest_output.manifest.total_chapters
    assert ip_output.covered_chapter_range == "1-89"
    assert ip_output.full_text_coverage_complete is True
    assert ip_output.global_merge_stable is True
    assert global_control.full_text_coverage_complete is True
    assert global_control.global_merge_stable is True
    assert global_control.covered_chunk_count == global_control.total_chunks
    assert global_control.covered_chapter_count == ingest_output.manifest.total_chapters
    assert readiness_report.gate_passed is True
    assert readiness_report.covered_chapter_range == "1-89"
    assert readiness_report.total_chunks == len(chunk_index.chunks)
    assert len(global_control.global_story_map) == len(chunk_bundle.extractions)
    assert character_bible.total_characters == len(global_control.character_bible)
    assert plot_timeline.total_events == len(ip_output.event_table.events)
    assert chunk_index.chunks[0].start_chapter_no == 1
    assert chunk_index.chunks[-1].end_chapter_no == ingest_output.manifest.total_chapters


def test_story_sanitizer_compresses_raw_excerpt_like_control_text(temp_env):
    large_sample_path = PROJECT_ROOT / "data" / "samples" / "urban_sweet" / "被退婚后玄学小祖宗闪婚绝命财阀(1).txt"
    ingest_output = NovelIngestAgent().run(
        NovelIngestInput(novel_id="novel_sanitizer_large", source_files=[str(large_sample_path)])
    )
    ip_output = IPDecomposerAgent().run(
        IPDecompositionInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
        )
    )
    service = StoryControlService()
    initial_control = service.build_initial_global_control(
        manifest=ingest_output.manifest,
        chapter_list=ingest_output.chapter_list,
    )
    chunk_index = service.build_chapter_chunk_index(ingest_output.chapter_list)
    chunk_bundle = service.extract_chunk_updates(
        chunk_index=chunk_index,
        chapter_list=ingest_output.chapter_list,
        ip_output=ip_output,
    )
    global_control = service.merge_global_control(
        initial_control=initial_control,
        manifest=ingest_output.manifest,
        ip_output=ip_output,
        chunk_index=chunk_index,
        chunk_bundle=chunk_bundle,
        effective_episode_count=60,
    )
    character_bible = service.build_character_bible_artifact(global_control=global_control)
    plot_timeline = service.build_plot_timeline_artifact(
        manifest=ingest_output.manifest,
        ip_output=ip_output,
        global_control=global_control,
    )
    readiness_report = service.build_full_text_readiness_report(
        manifest=ingest_output.manifest,
        ip_output=ip_output,
        chunk_index=chunk_index,
        chunk_bundle=chunk_bundle,
        global_control=global_control,
    )
    sanitized_story_control, sanitized_character_bible, sanitized_plot_timeline, sanitized_output = _sanitize_control_bundle(
        global_control,
        character_bible,
        plot_timeline,
        readiness_report,
    )

    assert sanitized_story_control.control_stage == "sanitized"
    assert sanitized_story_control.must_keep_candidates
    assert sanitized_output.reveal_plan.total_reveals >= 1
    assert sanitized_output.cleaned_text_count > 0
    assert all(len(item) <= 26 for item in sanitized_story_control.main_conflicts)
    assert all(len(beat.label) <= 26 for beat in sanitized_story_control.global_story_map[:8])
    assert all(len(item.title) <= 24 for item in sanitized_plot_timeline.timeline[:8])
    assert all("与" in axis and "：" in axis for item in sanitized_character_bible.characters for axis in item.relationship_axes)
    assert "车门打开" not in {item.character_name for item in sanitized_character_bible.characters}


def test_manual_target_length_can_override_auto_recommendation(temp_env, sample_file_path):
    ingest_output = NovelIngestAgent().run(
        NovelIngestInput(novel_id="novel_manual_override", source_files=[str(sample_file_path)])
    )
    ip_output = IPDecomposerAgent().run(
        IPDecompositionInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
        )
    )
    initial_rules = _resolve_initial_rules(
        ingest_output,
        target_length=100,
        requested_target_length="auto",
        planning_mode="auto",
    )
    (
        chunk_index,
        chunk_bundle,
        global_control,
        character_bible,
        plot_timeline,
        readiness_report,
    ) = _build_full_text_artifacts(
        ingest_output,
        ip_output,
        effective_episode_count=60,
    )
    project_evaluation = ProjectEvaluatorAgent().run(
        ProjectEvaluationInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
            ip_output=ip_output,
            resolved_rules=initial_rules,
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
        )
    )
    final_rules = _resolve_final_rules(
        ingest_output,
        target_length=80,
        requested_target_length=80,
        planning_mode="manual",
        subgenre=project_evaluation.recommended_subgenre,
        audience=initial_rules.target_audience or None,
    )
    chunk_index, chunk_bundle, raw_global_control = _build_story_control_contexts(
        ingest_output,
        ip_output,
        effective_episode_count=80,
    )
    character_bible = StoryControlService().build_character_bible_artifact(global_control=raw_global_control)
    plot_timeline = StoryControlService().build_plot_timeline_artifact(
        manifest=ingest_output.manifest,
        ip_output=ip_output,
        global_control=raw_global_control,
    )
    readiness_report = StoryControlService().build_full_text_readiness_report(
        manifest=ingest_output.manifest,
        ip_output=ip_output,
        chunk_index=chunk_index,
        chunk_bundle=chunk_bundle,
        global_control=raw_global_control,
    )
    global_control, _, _, _ = _sanitize_control_bundle(
        raw_global_control,
        character_bible,
        plot_timeline,
        readiness_report,
    )
    adaptation_output = CommercialAdapterAgent().run(
        CommercialAdapterInput(
            manifest=ingest_output.manifest,
            ip_output=ip_output,
            resolved_rules=final_rules,
            project_evaluation=project_evaluation,
            global_story_control=global_control,
        )
    )
    episode_output = EpisodePlannerAgent().run(
        EpisodePlannerInput(
            adaptation_strategy=adaptation_output.adaptation_strategy,
            character_function_map=adaptation_output.character_function_map,
            revenue_beat_plan=adaptation_output.revenue_beat_plan,
            resolved_rules=final_rules,
            global_story_control=global_control,
            target_length=80,
        )
    )

    assert adaptation_output.episode_count_plan.recommended_episode_count in {40, 60, 80, 100}
    assert len(episode_output.episode_cards) == 80


def test_ip_decomposer_model_mode_processes_all_chunks(
    temp_env,
    sample_file_path,
    monkeypatch: pytest.MonkeyPatch,
):
    ingest_output = NovelIngestAgent().run(
        NovelIngestInput(novel_id="novel_ip_model_mode", source_files=[str(sample_file_path)])
    )
    settings = Settings(
        ip_decomposer_generation_mode="model",
        ip_decomposer_model_fallback_to_heuristic=False,
        default_model_name="deepseek-reasoner",
        deepseek_api_key="test-key",
    )
    settings.ensure_directories()
    agent = IPDecomposerAgent(settings)
    call_counter = {"count": 0}

    def fake_structured_response(*, node_name, prompt, input_payload, response_model):
        assert node_name == agent.node_name
        chunk_scope = input_payload["chunk_scope"]
        call_counter["count"] += 1
        agent.openai_client._last_call_record = ModelCallRecord(
            actual_model_called=True,
            actual_model_id="deepseek-reasoner",
            token_usage=TokenUsage(input_tokens=10, output_tokens=5, total_tokens=15),
        )
        chapter_refs = chunk_scope["chapter_refs"]
        return response_model(
            chunk_id=chunk_scope["chunk_id"],
            chunk_label=chunk_scope["chunk_label"],
            start_chapter_no=chunk_scope["start_chapter_no"],
            end_chapter_no=chunk_scope["end_chapter_no"],
            chapter_refs=chapter_refs,
            major_characters=["林晚", "顾承曜"],
            new_characters=["林婉柔"] if call_counter["count"] == 1 else [],
            key_events=[
                f"{chunk_scope['chunk_label']}里女主被公开压制后当场反顶",
                f"{chunk_scope['chunk_label']}里男主第一次明确站队护短",
            ],
            relationship_changes=[f"林晚与顾承曜在{chunk_scope['chunk_label']}建立强绑定关系"],
            evidence_chapters=chapter_refs,
            confidence=0.88,
            hook_candidates=[f"{chunk_scope['chunk_label']}埋下身份反转问题"],
            payoff_candidates=[f"{chunk_scope['chunk_label']}预埋公开打脸兑现"],
            cut_candidates=["重复情绪拖延支线"],
            scope_summary=f"{chunk_scope['chunk_label']}完成主要关系推进和反击铺垫",
        )

    monkeypatch.setattr(agent.openai_client, "structured_response", fake_structured_response)

    output = agent.run(
        IPDecompositionInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
        )
    )

    assert isinstance(output, IPDecompositionOutput)
    assert output.full_text_coverage_complete is True
    assert output.covered_chapter_count == ingest_output.manifest.total_chapters
    assert output.chunk_count == call_counter["count"]
    assert output.character_roster.characters
    assert output.event_table.events
    assert "generation_mode=model" in output.rule_trace
    assert "decompose_source=model" in output.rule_trace
    assert agent.openai_client.get_last_call_record().actual_model_called is True
    assert agent.openai_client.get_last_call_record().token_usage.total_tokens > 0


def test_project_evaluator_model_mode_returns_valid_output(
    temp_env,
    sample_file_path,
    monkeypatch: pytest.MonkeyPatch,
):
    ingest_output = NovelIngestAgent().run(
        NovelIngestInput(novel_id="novel_project_eval_model", source_files=[str(sample_file_path)])
    )
    ip_output = IPDecomposerAgent().run(
        IPDecompositionInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
        )
    )
    initial_rules = _resolve_initial_rules(
        ingest_output,
        target_length=100,
        requested_target_length="auto",
        planning_mode="auto",
    )
    (
        chunk_index,
        chunk_bundle,
        global_control,
        character_bible,
        plot_timeline,
        readiness_report,
    ) = _build_full_text_artifacts(
        ingest_output,
        ip_output,
        effective_episode_count=60,
    )
    settings = Settings(
        project_evaluator_generation_mode="model",
        project_evaluator_model_fallback_to_heuristic=False,
        default_model_name="deepseek-reasoner",
        deepseek_api_key="test-key",
    )
    settings.ensure_directories()
    agent = ProjectEvaluatorAgent(settings)

    def fake_structured_response(*, node_name, prompt, input_payload, response_model):
        assert node_name == agent.node_name
        assert input_payload["full_text_readiness_report"]["gate_passed"] is True
        assert input_payload["character_bible"]["total_characters"] >= 1
        heuristic = response_model(**input_payload["reference_heuristic_evaluation"])
        agent.openai_client._last_call_record = ModelCallRecord(
            actual_model_called=True,
            actual_model_id="deepseek-reasoner",
            token_usage=TokenUsage(input_tokens=120, output_tokens=60, total_tokens=180),
        )
        return heuristic.model_copy(
            update={
                "recommendation": "建议进入正式改编，优先按 urban_sweet 方向推进，并以 60 集为主规划。",
                "strengths": ["核心绑定强，开局钩子快，适合短剧转化。"],
                "risks": ["中后段支线仍需压缩，避免情绪拖延。"],
            }
        )

    monkeypatch.setattr(agent.openai_client, "structured_response", fake_structured_response)

    output = agent.run(
        ProjectEvaluationInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
            ip_output=ip_output,
            resolved_rules=initial_rules,
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
        )
    )

    assert isinstance(output, ProjectEvaluationOutput)
    assert output.recommendation
    assert output.episode_count_candidates
    assert output.episode_count_reasoning
    assert output.strengths
    assert output.risks
    assert "generation_mode=model" in output.rule_trace
    assert "evaluation_source=model" in output.rule_trace


def test_story_sanitizer_model_mode_returns_valid_output(
    temp_env,
    sample_file_path,
    monkeypatch: pytest.MonkeyPatch,
):
    ingest_output = NovelIngestAgent().run(
        NovelIngestInput(novel_id="novel_story_sanitizer_model", source_files=[str(sample_file_path)])
    )
    ip_output = IPDecomposerAgent().run(
        IPDecompositionInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
        )
    )
    chunk_index, chunk_bundle, raw_global_control = _build_story_control_contexts(
        ingest_output,
        ip_output,
        effective_episode_count=60,
    )
    character_bible = StoryControlService().build_character_bible_artifact(global_control=raw_global_control)
    plot_timeline = StoryControlService().build_plot_timeline_artifact(
        manifest=ingest_output.manifest,
        ip_output=ip_output,
        global_control=raw_global_control,
    )
    readiness_report = StoryControlService().build_full_text_readiness_report(
        manifest=ingest_output.manifest,
        ip_output=ip_output,
        chunk_index=chunk_index,
        chunk_bundle=chunk_bundle,
        global_control=raw_global_control,
    )
    settings = Settings(
        story_sanitizer_generation_mode="model",
        story_sanitizer_model_fallback_to_heuristic=False,
        default_model_name="deepseek-reasoner",
        deepseek_api_key="test-key",
    )
    settings.ensure_directories()
    agent = StorySanitizerAgent(settings)

    def fake_structured_response(*, node_name, prompt, input_payload, response_model):
        assert node_name == agent.node_name
        assert input_payload["full_text_readiness_report"]["gate_passed"] is True
        heuristic = response_model(**input_payload["reference_heuristic_sanitized_output"])
        agent.openai_client._last_call_record = ModelCallRecord(
            actual_model_called=True,
            actual_model_id="deepseek-reasoner",
            token_usage=TokenUsage(input_tokens=90, output_tokens=40, total_tokens=130),
        )
        return heuristic.model_copy(
            update={
                "cleaned_text_count": heuristic.cleaned_text_count + 5,
            }
        )

    monkeypatch.setattr(agent.openai_client, "structured_response", fake_structured_response)

    output = agent.run(
        StorySanitizerInput(
            global_story_control=raw_global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
        )
    )

    assert isinstance(output, StorySanitizerOutput)
    assert output.sanitized_story_control.control_stage == "sanitized"
    assert output.sanitized_character_bible.characters
    assert output.sanitized_plot_timeline.timeline
    assert output.reveal_plan.reveals
    assert "generation_mode=model" in output.rule_trace
    assert "sanitizer_source=model" in output.rule_trace


def test_commercial_adapter_model_mode_returns_valid_strategy(temp_env, sample_file_path, monkeypatch: pytest.MonkeyPatch):
    ingest_output = NovelIngestAgent().run(
        NovelIngestInput(novel_id="novel_model_mode", source_files=[str(sample_file_path)])
    )
    ip_output = IPDecomposerAgent().run(
        IPDecompositionInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
        )
    )
    initial_rules = _resolve_initial_rules(
        ingest_output,
        target_length=100,
        requested_target_length="auto",
        planning_mode="auto",
    )
    (
        chunk_index,
        chunk_bundle,
        global_control,
        character_bible,
        plot_timeline,
        readiness_report,
    ) = _build_full_text_artifacts(
        ingest_output,
        ip_output,
        effective_episode_count=60,
    )
    project_evaluation = ProjectEvaluatorAgent().run(
        ProjectEvaluationInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
            ip_output=ip_output,
            resolved_rules=initial_rules,
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
        )
    )
    final_rules = _resolve_final_rules(
        ingest_output,
        target_length=project_evaluation.recommended_episode_count,
        requested_target_length="auto",
        planning_mode="auto",
        subgenre=project_evaluation.recommended_subgenre,
        audience=initial_rules.target_audience or None,
    )
    settings = Settings(
        commercial_adapter_generation_mode="model",
        commercial_adapter_model_fallback_to_heuristic=False,
        openai_api_key="test-key",
    )
    settings.ensure_directories()
    agent = CommercialAdapterAgent(settings)

    def fake_structured_response(*, node_name, prompt, input_payload, response_model):
        assert node_name == agent.node_name
        assert "project_evaluator_summary" in input_payload
        assert input_payload["resolved_business_rules_summary"]["chosen_subgenre"] == final_rules.chosen_subgenre
        assert input_payload["character_bible"]["total_characters"] >= 1
        assert input_payload["plot_timeline"]["total_events"] >= 1
        assert input_payload["full_text_readiness_report"]["gate_passed"] is True
        return response_model(
            project_logline="替嫁婚局被重构成强绑定反击线，女主借婚局翻盘。",
            target_audience=final_rules.target_audience,
            short_drama_subgenre=final_rules.chosen_subgenre,
            core_relationship_engine="forced_binding: 闪婚",
            primary_emotional_loop=["承压", "偏爱兑现", "公开反击"],
            must_keep_elements=["替嫁婚局", "公开打脸", "车祸真相线"],
            must_cut_elements=["重复家庭支线", "拖慢节奏的误会回合"],
            merged_roles=["闺蜜与职场助攻功能整合"],
            frontloaded_payoffs=["护短(protection)", "公开反转(public_reversal)"],
            monetization_beats=["9-10集放大护短偏爱并切付费停点", "19-20集放大身份差与公开站队"],
            production_constraints=["优先室内高复用场景", "主要用双人和三人冲突场完成推进"],
            source_refs=["ch_1", "ch_2", "ch_3"],
        )

    monkeypatch.setattr(agent.openai_client, "structured_response", fake_structured_response)

    output = agent.run(
        CommercialAdapterInput(
            manifest=ingest_output.manifest,
            ip_output=ip_output,
            resolved_rules=final_rules,
            project_evaluation=project_evaluation,
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
        )
    )

    assert isinstance(output.adaptation_strategy, AdaptationStrategy)
    assert output.adaptation_strategy.project_logline
    assert output.adaptation_strategy.short_drama_subgenre == final_rules.chosen_subgenre
    assert output.adaptation_strategy.short_drama_subgenre == project_evaluation.recommended_subgenre
    assert output.adaptation_strategy.frontloaded_payoffs
    assert output.adaptation_strategy.monetization_beats
    assert output.project_evaluation_summary.recommended_episode_count == project_evaluation.recommended_episode_count
    assert "generation_mode=model" in output.rule_trace
    assert "strategy_source=model" in output.rule_trace


def test_episode_planner_model_mode_returns_valid_output(
    temp_env,
    sample_file_path,
    monkeypatch: pytest.MonkeyPatch,
):
    ingest_output = NovelIngestAgent().run(
        NovelIngestInput(novel_id="novel_episode_model_mode", source_files=[str(sample_file_path)])
    )
    ip_output = IPDecomposerAgent().run(
        IPDecompositionInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
        )
    )
    initial_rules = _resolve_initial_rules(
        ingest_output,
        target_length=100,
        requested_target_length="auto",
        planning_mode="auto",
    )
    (
        chunk_index,
        chunk_bundle,
        global_control,
        character_bible,
        plot_timeline,
        readiness_report,
    ) = _build_full_text_artifacts(
        ingest_output,
        ip_output,
        effective_episode_count=60,
    )
    project_evaluation = ProjectEvaluatorAgent().run(
        ProjectEvaluationInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
            ip_output=ip_output,
            resolved_rules=initial_rules,
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
        )
    )
    final_rules = _resolve_final_rules(
        ingest_output,
        target_length=project_evaluation.recommended_episode_count,
        requested_target_length="auto",
        planning_mode="auto",
        subgenre=project_evaluation.recommended_subgenre,
        audience=initial_rules.target_audience or None,
    )
    adaptation_output = CommercialAdapterAgent().run(
        CommercialAdapterInput(
            manifest=ingest_output.manifest,
            ip_output=ip_output,
            resolved_rules=final_rules,
            project_evaluation=project_evaluation,
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
        )
    )
    settings = Settings(
        episode_planner_generation_mode="model",
        episode_planner_model_fallback_to_heuristic=False,
        openai_api_key="test-key",
    )
    settings.ensure_directories()
    agent = EpisodePlannerAgent(settings)

    def fake_structured_response(*, node_name, prompt, input_payload, response_model):
        assert node_name == agent.node_name
        assert input_payload["resolved_business_rules_summary"]["chosen_subgenre"] == final_rules.chosen_subgenre
        assert input_payload["output_contract"]["total_episodes"] == final_rules.effective_target_length
        assert input_payload["character_bible"]["total_characters"] >= 1
        assert input_payload["plot_timeline"]["total_events"] >= 1
        assert input_payload["full_text_readiness_report"]["gate_passed"] is True
        return response_model(
            season_plan=SeasonPlan(
                season_title=final_rules.chosen_subgenre,
                season_hook=adaptation_output.adaptation_strategy.project_logline,
                total_episodes=final_rules.effective_target_length,
                act_breaks=["1-10: setup_binding", "11-30: escalation"],
                escalation_curve=["binding / pressure", "reversal / monetization"],
            ),
            episode_cards=[
                EpisodeCard(
                    episode_no=1,
                    objective="Bind the leads and expose the pressure source.",
                    conflict="The forced relationship starts under public pressure.",
                    new_information="A mandatory opening beat lands immediately.",
                    emotional_shift="Distrust turns into reluctant binding.",
                    payoff="An early protection beat lands in public.",
                    cliffhanger="The hidden leverage is revealed at the door.",
                    clip_potential="high",
                    paywall_candidate=False,
                    planning_flags=["binding_or_core_conflict", "early_payoff"],
                    source_refs=["ch_1"],
                ),
                EpisodeCard(
                    episode_no=8,
                    objective="Push the first real reversal.",
                    conflict="The leads take opposite risks to hold the alliance.",
                    new_information="A stronger identity gap is exposed.",
                    emotional_shift="Suspicion flips into active alliance.",
                    payoff="A public reversal resets the board.",
                    cliffhanger="The antagonist realizes the old trap failed.",
                    clip_potential="high",
                    paywall_candidate=False,
                    planning_flags=["major_reversal", "strong_reveal"],
                    source_refs=["ch_2"],
                ),
                EpisodeCard(
                    episode_no=10,
                    objective="Convert the reveal into a paywall hook.",
                    conflict="The public fallout threatens the fragile relationship.",
                    new_information="The next move now carries a direct price.",
                    emotional_shift="The leads move from testing to choosing sides.",
                    payoff="A second visible payoff confirms the momentum.",
                    cliffhanger="A new witness arrives with the missing proof.",
                    clip_potential="high",
                    paywall_candidate=True,
                    planning_flags=["major_hook", "paywall_candidate"],
                    source_refs=["ch_3"],
                ),
            ],
            rule_trace=["stubbed_model_output"],
        )

    monkeypatch.setattr(agent.openai_client, "structured_response", fake_structured_response)

    output = agent.run(
        EpisodePlannerInput(
            adaptation_strategy=adaptation_output.adaptation_strategy,
            character_function_map=adaptation_output.character_function_map,
            revenue_beat_plan=adaptation_output.revenue_beat_plan,
            resolved_rules=final_rules,
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
            target_length=project_evaluation.recommended_episode_count,
        )
    )

    assert isinstance(output, EpisodePlannerOutput)
    assert output.season_plan.total_episodes == final_rules.effective_target_length
    assert len(output.episode_cards) == final_rules.effective_target_length
    assert output.episode_cards[0].objective
    assert any("early_payoff" in card.planning_flags for card in output.episode_cards[:5])
    assert any(
        "major_reversal" in card.planning_flags or "strong_reveal" in card.planning_flags
        for card in output.episode_cards[:10]
    )
    assert any(card.paywall_candidate for card in output.episode_cards[:30])
    assert "generation_mode=model" in output.rule_trace
    assert "plan_source=model" in output.rule_trace


def test_script_writer_model_mode_returns_valid_output(
    temp_env,
    sample_file_path,
    monkeypatch: pytest.MonkeyPatch,
):
    ingest_output = NovelIngestAgent().run(
        NovelIngestInput(novel_id="novel_script_model_mode", source_files=[str(sample_file_path)])
    )
    ip_output = IPDecomposerAgent().run(
        IPDecompositionInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
        )
    )
    initial_rules = _resolve_initial_rules(
        ingest_output,
        target_length=40,
        requested_target_length=40,
        planning_mode="manual",
    )
    (
        chunk_index,
        chunk_bundle,
        global_control,
        character_bible,
        plot_timeline,
        readiness_report,
    ) = _build_full_text_artifacts(
        ingest_output,
        ip_output,
        effective_episode_count=40,
    )
    project_evaluation = ProjectEvaluatorAgent().run(
        ProjectEvaluationInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
            ip_output=ip_output,
            resolved_rules=initial_rules,
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
        )
    )
    final_rules = _resolve_final_rules(
        ingest_output,
        target_length=40,
        requested_target_length=40,
        planning_mode="manual",
        subgenre=project_evaluation.recommended_subgenre,
        audience=initial_rules.target_audience or None,
    )
    adaptation_output = CommercialAdapterAgent().run(
        CommercialAdapterInput(
            manifest=ingest_output.manifest,
            ip_output=ip_output,
            resolved_rules=final_rules,
            project_evaluation=project_evaluation,
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
        )
    )
    episode_output = EpisodePlannerAgent().run(
        EpisodePlannerInput(
            adaptation_strategy=adaptation_output.adaptation_strategy,
            character_function_map=adaptation_output.character_function_map,
            revenue_beat_plan=adaptation_output.revenue_beat_plan,
            resolved_rules=final_rules,
            global_story_control=global_control,
            target_length=40,
        )
    )
    script_batch_context = _build_script_batch_context(
        global_control,
        chunk_bundle,
        episode_output.episode_cards[:10],
        effective_episode_count=40,
    )
    settings = Settings(
        script_writer_generation_mode="model",
        script_writer_model_fallback_to_heuristic=False,
        default_model_name="deepseek-reasoner",
        deepseek_api_key="test-key",
    )
    settings.ensure_directories()
    agent = ScriptWriterAgent(settings)

    def fake_structured_response(*, node_name, prompt, input_payload, response_model):
        assert node_name == agent.node_name
        assert input_payload["resolved_business_rules_summary"]["chosen_subgenre"] == final_rules.chosen_subgenre
        assert len(input_payload["selected_episode_cards"]) == 10
        assert input_payload["character_bible"]["total_characters"] >= 1
        assert input_payload["plot_timeline"]["total_events"] >= 1
        assert input_payload["full_text_readiness_report"]["gate_passed"] is True
        reference_scripts = response_model(**input_payload["reference_heuristic_scripts"]).episode_scripts
        boosted_scripts: list[EpisodeScript] = []
        for script in reference_scripts[:2]:
            boosted_scripts.append(
                EpisodeScript(
                    episode_no=script.episode_no,
                    title=script.title,
                    opening_hook=script.opening_hook,
                    scenes=script.scenes,
                    closing_hook=script.closing_hook,
                    writing_flags=[*script.writing_flags, "model_polish"],
                    source_refs=script.source_refs,
                )
            )
        return response_model(
            episode_scripts=boosted_scripts,
            rule_trace=["stubbed_model_output"],
        )

    monkeypatch.setattr(agent.openai_client, "structured_response", fake_structured_response)

    output = agent.run(
        ScriptWriterInput(
            episode_cards=episode_output.episode_cards[:10],
            adaptation_strategy=adaptation_output.adaptation_strategy,
            character_function_map=adaptation_output.character_function_map,
            style_guide=StyleGuide(
                tone=" / ".join(final_rules.style_guide.tone_by_subgenre[final_rules.chosen_subgenre].tone),
                dialogue_rules=[
                    f"Max average line length {final_rules.style_guide.dialogue_rules.max_avg_chars_per_line}",
                    *final_rules.style_guide.dialogue_rules.prefer[:2],
                ],
                pacing_rules=["Fast", "Sharp", "Hooked"],
                source_refs=adaptation_output.adaptation_strategy.source_refs,
            ),
            resolved_rules=final_rules,
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
            script_batch_context=script_batch_context,
        )
    )

    assert isinstance(output, ScriptWriterOutput)
    assert len(output.episode_scripts) == 10
    assert all(script.scenes for script in output.episode_scripts)
    assert all(scene.time_of_day for script in output.episode_scripts for scene in script.scenes)
    assert all(scene.weather for script in output.episode_scripts for scene in script.scenes)
    assert all("首批剧本写作" not in scene.action for script in output.episode_scripts for scene in script.scenes)
    assert all("围绕“" not in scene.action for script in output.episode_scripts for scene in script.scenes)
    assert average_dialogue_length(output) <= 18
    total_scenes = sum(len(script.scenes) for script in output.episode_scripts)
    exit_hooks = sum(1 for script in output.episode_scripts for scene in script.scenes if scene.exit_hook)
    assert exit_hooks / total_scenes >= 0.7
    assert "generation_mode=model" in output.rule_trace
    assert "script_source=model" in output.rule_trace


def test_qa_growth_model_mode_returns_valid_output(
    temp_env,
    sample_file_path,
    monkeypatch: pytest.MonkeyPatch,
):
    ingest_output = NovelIngestAgent().run(
        NovelIngestInput(novel_id="novel_qa_model_mode", source_files=[str(sample_file_path)])
    )
    ip_output = IPDecomposerAgent().run(
        IPDecompositionInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
        )
    )
    initial_rules = _resolve_initial_rules(
        ingest_output,
        target_length=40,
        requested_target_length=40,
        planning_mode="manual",
    )
    (
        chunk_index,
        chunk_bundle,
        global_control,
        character_bible,
        plot_timeline,
        readiness_report,
    ) = _build_full_text_artifacts(
        ingest_output,
        ip_output,
        effective_episode_count=40,
    )
    project_evaluation = ProjectEvaluatorAgent().run(
        ProjectEvaluationInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
            ip_output=ip_output,
            resolved_rules=initial_rules,
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
        )
    )
    final_rules = _resolve_final_rules(
        ingest_output,
        target_length=40,
        requested_target_length=40,
        planning_mode="manual",
        subgenre=project_evaluation.recommended_subgenre,
        audience=initial_rules.target_audience or None,
    )
    chunk_index, chunk_bundle, raw_global_control = _build_story_control_contexts(
        ingest_output,
        ip_output,
        effective_episode_count=40,
    )
    character_bible = StoryControlService().build_character_bible_artifact(global_control=raw_global_control)
    plot_timeline = StoryControlService().build_plot_timeline_artifact(
        manifest=ingest_output.manifest,
        ip_output=ip_output,
        global_control=raw_global_control,
    )
    readiness_report = StoryControlService().build_full_text_readiness_report(
        manifest=ingest_output.manifest,
        ip_output=ip_output,
        chunk_index=chunk_index,
        chunk_bundle=chunk_bundle,
        global_control=raw_global_control,
    )
    global_control, _, _, _ = _sanitize_control_bundle(
        raw_global_control,
        character_bible,
        plot_timeline,
        readiness_report,
    )
    adaptation_output = CommercialAdapterAgent().run(
        CommercialAdapterInput(
            manifest=ingest_output.manifest,
            ip_output=ip_output,
            resolved_rules=final_rules,
            project_evaluation=project_evaluation,
            global_story_control=global_control,
        )
    )
    episode_output = EpisodePlannerAgent().run(
        EpisodePlannerInput(
            adaptation_strategy=adaptation_output.adaptation_strategy,
            character_function_map=adaptation_output.character_function_map,
            revenue_beat_plan=adaptation_output.revenue_beat_plan,
            resolved_rules=final_rules,
            global_story_control=global_control,
            target_length=40,
        )
    )
    script_batch_context = _build_script_batch_context(
        global_control,
        chunk_bundle,
        episode_output.episode_cards[:10],
        effective_episode_count=40,
    )
    script_output = ScriptWriterAgent().run(
        ScriptWriterInput(
            episode_cards=episode_output.episode_cards[:10],
            adaptation_strategy=adaptation_output.adaptation_strategy,
            character_function_map=adaptation_output.character_function_map,
            style_guide=StyleGuide(
                tone=" / ".join(final_rules.style_guide.tone_by_subgenre[final_rules.chosen_subgenre].tone),
                dialogue_rules=[
                    f"Max average line length {final_rules.style_guide.dialogue_rules.max_avg_chars_per_line}",
                    *final_rules.style_guide.dialogue_rules.prefer[:2],
                ],
                pacing_rules=["Fast", "Sharp", "Hooked"],
                source_refs=adaptation_output.adaptation_strategy.source_refs,
            ),
            resolved_rules=final_rules,
            global_story_control=global_control,
            script_batch_context=script_batch_context,
        )
    )
    settings = Settings(
        qa_growth_generation_mode="model",
        qa_growth_model_fallback_to_heuristic=False,
        default_model_name="deepseek-reasoner",
        deepseek_api_key="test-key",
    )
    settings.ensure_directories()
    agent = QAGrowthAgent(settings)

    def fake_structured_response(*, node_name, prompt, input_payload, response_model):
        assert node_name == agent.node_name
        assert input_payload["resolved_business_rules_summary"]["chosen_subgenre"] == final_rules.chosen_subgenre
        reference_output = response_model(**input_payload["reference_heuristic_qa"])
        return response_model(
            quality_report=reference_output.quality_report,
            growth_package=reference_output.growth_package,
            revision_plan=reference_output.revision_plan,
            episode_scores=reference_output.episode_scores,
            rule_trace=["stubbed_model_output"],
        )

    monkeypatch.setattr(agent.openai_client, "structured_response", fake_structured_response)

    output = agent.run(
        QAGrowthInput(
            season_plan=episode_output.season_plan,
            episode_cards=episode_output.episode_cards,
            episode_scripts=script_output.episode_scripts,
            adaptation_strategy=adaptation_output.adaptation_strategy,
            resolved_rules=final_rules,
        )
    )

    assert isinstance(output, QAGrowthOutput)
    assert output.quality_report.overall_score > 0
    assert output.quality_report.pacing_score > 0
    assert output.quality_report.hook_density_score > 0
    assert output.quality_report.monetization_readiness_score > 0
    assert output.quality_report.issues
    assert output.quality_report.fixes
    assert len(output.growth_package.cover_titles) >= 30
    assert output.growth_package.recommended_episodes
    assert "generation_mode=model" in output.rule_trace
    assert "qa_source=model" in output.rule_trace


@pytest.mark.parametrize("target_count", [40, 60, 80, 100])
def test_episode_planner_supports_all_episode_tiers(temp_env, sample_file_path, target_count: int):
    ingest_output = NovelIngestAgent().run(
        NovelIngestInput(novel_id=f"novel_tier_{target_count}", source_files=[str(sample_file_path)])
    )
    ip_output = IPDecomposerAgent().run(
        IPDecompositionInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
        )
    )
    initial_rules = _resolve_initial_rules(
        ingest_output,
        target_length=100,
        requested_target_length="auto",
        planning_mode="auto",
    )
    (
        chunk_index,
        chunk_bundle,
        global_control,
        character_bible,
        plot_timeline,
        readiness_report,
    ) = _build_full_text_artifacts(
        ingest_output,
        ip_output,
        effective_episode_count=target_count,
    )
    project_evaluation = ProjectEvaluatorAgent().run(
        ProjectEvaluationInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
            ip_output=ip_output,
            resolved_rules=initial_rules,
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
        )
    )
    final_rules = _resolve_final_rules(
        ingest_output,
        target_length=target_count,
        requested_target_length=target_count,
        planning_mode="manual",
        subgenre=project_evaluation.recommended_subgenre,
        audience=initial_rules.target_audience or None,
    )
    chunk_index, chunk_bundle, raw_global_control = _build_story_control_contexts(
        ingest_output,
        ip_output,
        effective_episode_count=target_count,
    )
    character_bible = StoryControlService().build_character_bible_artifact(global_control=raw_global_control)
    plot_timeline = StoryControlService().build_plot_timeline_artifact(
        manifest=ingest_output.manifest,
        ip_output=ip_output,
        global_control=raw_global_control,
    )
    readiness_report = StoryControlService().build_full_text_readiness_report(
        manifest=ingest_output.manifest,
        ip_output=ip_output,
        chunk_index=chunk_index,
        chunk_bundle=chunk_bundle,
        global_control=raw_global_control,
    )
    global_control, _, _, _ = _sanitize_control_bundle(
        raw_global_control,
        character_bible,
        plot_timeline,
        readiness_report,
    )
    adaptation_output = CommercialAdapterAgent().run(
        CommercialAdapterInput(
            manifest=ingest_output.manifest,
            ip_output=ip_output,
            resolved_rules=final_rules,
            project_evaluation=project_evaluation,
            global_story_control=global_control,
        )
    )
    episode_output = EpisodePlannerAgent().run(
        EpisodePlannerInput(
            adaptation_strategy=adaptation_output.adaptation_strategy,
            character_function_map=adaptation_output.character_function_map,
            revenue_beat_plan=adaptation_output.revenue_beat_plan,
            resolved_rules=final_rules,
            global_story_control=global_control,
            target_length=100,
        )
    )

    assert final_rules.season_template_rule.target_episode_count == target_count
    assert episode_output.season_plan.total_episodes == target_count
    assert len(episode_output.episode_cards) == target_count
    assert f"effective_episode_count={target_count}" in episode_output.rule_trace


def test_qa_growth_works_in_sixty_episode_mode(temp_env, sample_file_path):
    ingest_output = NovelIngestAgent().run(
        NovelIngestInput(novel_id="novel_qa_60", source_files=[str(sample_file_path)])
    )
    ip_output = IPDecomposerAgent().run(
        IPDecompositionInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
        )
    )
    initial_rules = _resolve_initial_rules(
        ingest_output,
        target_length=100,
        requested_target_length="auto",
        planning_mode="auto",
    )
    (
        chunk_index,
        chunk_bundle,
        global_control,
        character_bible,
        plot_timeline,
        readiness_report,
    ) = _build_full_text_artifacts(
        ingest_output,
        ip_output,
        effective_episode_count=60,
    )
    project_evaluation = ProjectEvaluatorAgent().run(
        ProjectEvaluationInput(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
            ip_output=ip_output,
            resolved_rules=initial_rules,
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
        )
    )
    final_rules = _resolve_final_rules(
        ingest_output,
        target_length=60,
        requested_target_length="auto",
        planning_mode="auto",
        subgenre=project_evaluation.recommended_subgenre,
        audience=initial_rules.target_audience or None,
    )
    adaptation_output = CommercialAdapterAgent().run(
        CommercialAdapterInput(
            manifest=ingest_output.manifest,
            ip_output=ip_output,
            resolved_rules=final_rules,
            project_evaluation=project_evaluation,
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
        )
    )
    episode_output = EpisodePlannerAgent().run(
        EpisodePlannerInput(
            adaptation_strategy=adaptation_output.adaptation_strategy,
            character_function_map=adaptation_output.character_function_map,
            revenue_beat_plan=adaptation_output.revenue_beat_plan,
            resolved_rules=final_rules,
            global_story_control=global_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=readiness_report,
            target_length=60,
        )
    )
    script_batch_context = _build_script_batch_context(
        global_control,
        chunk_bundle,
        episode_output.episode_cards[:10],
        effective_episode_count=60,
    )
    script_output = ScriptWriterAgent().run(
        ScriptWriterInput(
            episode_cards=episode_output.episode_cards[:10],
            adaptation_strategy=adaptation_output.adaptation_strategy,
            character_function_map=adaptation_output.character_function_map,
            style_guide=StyleGuide(
                tone=" / ".join(final_rules.style_guide.tone_by_subgenre[final_rules.chosen_subgenre].tone),
                dialogue_rules=[
                    f"平均每句不超过 {final_rules.style_guide.dialogue_rules.max_avg_chars_per_line} 字",
                    *final_rules.style_guide.dialogue_rules.prefer[:2],
                ],
                pacing_rules=["快节奏", "强钩子", "信息新增"],
                source_refs=adaptation_output.adaptation_strategy.source_refs,
            ),
            resolved_rules=final_rules,
            global_story_control=global_control,
            script_batch_context=script_batch_context,
        )
    )
    qa_output = QAGrowthAgent().run(
        QAGrowthInput(
            season_plan=episode_output.season_plan,
            episode_cards=episode_output.episode_cards,
            episode_scripts=script_output.episode_scripts,
            adaptation_strategy=adaptation_output.adaptation_strategy,
            resolved_rules=final_rules,
        )
    )

    assert episode_output.season_plan.total_episodes == 60
    assert qa_output.quality_report.overall_score > 0
    assert qa_output.growth_package.recommended_episodes
    assert max(qa_output.growth_package.recommended_episodes) <= 60
    assert "actual_episode_count=60" in qa_output.rule_trace
