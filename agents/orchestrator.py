from __future__ import annotations

import json
from time import perf_counter
from typing import Any

from agents.commercial_adapter import CommercialAdapterAgent
from agents.episode_planner import EpisodePlannerAgent
from agents.ip_decomposer import IPDecomposerAgent
from agents.novel_ingest import NovelIngestAgent
from agents.project_evaluator import ProjectEvaluatorAgent
from agents.qa_growth import QAGrowthAgent
from agents.script_writer import ScriptWriterAgent
from agents.story_sanitizer import StorySanitizerAgent
from config import Settings, get_settings
from schemas.adaptation import CommercialAdapterInput, CommercialAdapterOutput
from schemas.business_rules import ResolvedBusinessRules, RulesResolutionInput
from schemas.common import (
    FullTextProcessingStatus,
    GenerationMode,
    NodeName,
    PlanningMode,
    RunMode,
    RunQualityLevel,
    RunStatus,
    TokenUsage,
    normalize_requested_target_length,
    requested_run_quality_level,
    resolve_planning_mode,
)
from schemas.control import (
    BatchContinuitySummary,
    CharacterBibleArtifact,
    ChapterChunkIndex,
    ChunkExtractionBundle,
    FullTextReadinessReport,
    GlobalStoryControl,
    PlotTimelineArtifact,
    RevealPlanArtifact,
    ScriptBatchContext,
    StorySanitizerInput,
    StorySanitizerOutput,
)
from schemas.ip import IPDecompositionInput, IPDecompositionOutput
from schemas.novel import NovelIngestInput, NovelIngestOutput
from schemas.qa import QAGrowthInput
from schemas.evaluation import ProjectEvaluationInput, ProjectEvaluationOutput
from schemas.script import ScriptWriterInput, ScriptWriterOutput, StyleGuide
from schemas.season import EpisodePlannerInput, EpisodePlannerOutput
from services.persistence import PersistenceService
from services.rules_loader import RulesLoader
from services.rules_resolver import RulesResolver
from services.story_control import StoryControlService
from services.storage import LocalStorage
from services.tracing import build_trace_record, new_run_id, new_trace_id, utc_now


class PipelineOrchestrator:
    def __init__(
        self,
        persistence: PersistenceService | None = None,
        storage: LocalStorage | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.persistence = persistence or PersistenceService(self.settings)
        self.storage = storage or LocalStorage(self.settings)
        self.rules_loader = RulesLoader(self.settings)
        self.rules_resolver = RulesResolver(self.settings)
        self.story_control_service = StoryControlService()
        self.agents = {
            NodeName.novel_ingest: NovelIngestAgent(self.settings),
            NodeName.ip_decomposer: IPDecomposerAgent(self.settings),
            NodeName.story_sanitizer: StorySanitizerAgent(self.settings),
            NodeName.project_evaluator: ProjectEvaluatorAgent(self.settings),
            NodeName.commercial_adapter: CommercialAdapterAgent(self.settings),
            NodeName.episode_planner: EpisodePlannerAgent(self.settings),
            NodeName.script_writer: ScriptWriterAgent(self.settings),
            NodeName.qa_growth: QAGrowthAgent(self.settings),
        }

    def start_run(
        self,
        novel_id: str,
        target_length: int | str = "auto",
        planning_mode: PlanningMode | str | None = None,
        generate_scripts: bool = True,
        run_mode: RunMode = RunMode.full,
        operator_notes: str | None = None,
    ) -> dict[str, Any]:
        requested_target_length, resolved_planning_mode = resolve_planning_mode(target_length, planning_mode)
        initial_target_length = (
            requested_target_length
            if isinstance(requested_target_length, int)
            else self.settings.default_target_length
        )
        run_id = new_run_id()
        trace_id = new_trace_id()
        self.persistence.create_run(
            run_id=run_id,
            novel_id=novel_id,
            trace_id=trace_id,
            target_length=initial_target_length,
            requested_target_length=str(requested_target_length),
            planning_mode=resolved_planning_mode,
            run_mode=run_mode,
            generate_scripts=generate_scripts if run_mode != RunMode.evaluate_only else False,
            operator_notes=operator_notes,
            selected_model_name=self.agents[NodeName.novel_ingest].model_id,
        )
        try:
            self.run_pipeline(
                run_id,
                stop_after_node=NodeName.project_evaluator if run_mode == RunMode.evaluate_only else None,
            )
        except Exception:
            return self.get_run_snapshot(run_id)
        return self.get_run_snapshot(run_id)

    def run_pipeline(
        self,
        run_id: str,
        *,
        chosen_subgenre: str | None = None,
        target_audience: str | None = None,
        stop_after_node: NodeName | None = None,
    ) -> dict[str, Any]:
        run = self.persistence.get_run(run_id)
        self.persistence.update_run_status(run_id, RunStatus.running, current_node=NodeName.novel_ingest.value)
        try:
            rules_bundle = self.rules_loader.load_bundle()
            source_files = self.persistence.get_novel_source_paths(run.novel_id)
            ingest_output = self._execute_node(
                run_id=run_id,
                node_name=NodeName.novel_ingest,
                payload=NovelIngestInput(novel_id=run.novel_id, source_files=source_files),
            )
            initial_global_control = self._build_initial_global_control(
                run_id=run_id,
                ingest_output=ingest_output,
            )
            ip_output = self._execute_node(
                run_id=run_id,
                node_name=NodeName.ip_decomposer,
                payload=IPDecompositionInput(
                    manifest=ingest_output.manifest,
                    chapter_list=ingest_output.chapter_list,
                ),
            )
            chunk_index, chunk_bundle = self._build_chunk_control_artifacts(
                run_id=run_id,
                ingest_output=ingest_output,
                ip_output=ip_output,
            )
            preliminary_global_story_control = self._merge_global_story_control(
                run_id=run_id,
                initial_global_control=initial_global_control,
                ingest_output=ingest_output,
                ip_output=ip_output,
                chunk_index=chunk_index,
                chunk_bundle=chunk_bundle,
                effective_target_length=run.target_length,
            )
            preliminary_character_bible = self._load_artifact_model(
                run_id,
                "character_bible.json",
                CharacterBibleArtifact,
            )
            preliminary_plot_timeline = self._load_artifact_model(
                run_id,
                "plot_timeline.json",
                PlotTimelineArtifact,
            )
            full_text_readiness = self._build_full_text_readiness_report(
                run_id=run_id,
                ingest_output=ingest_output,
                ip_output=ip_output,
                chunk_index=chunk_index,
                chunk_bundle=chunk_bundle,
                global_story_control=preliminary_global_story_control,
            )
            self._ensure_full_text_readiness_or_stop(full_text_readiness)
            preliminary_sanitized = self._run_story_sanitizer(
                run_id=run_id,
                global_story_control=preliminary_global_story_control,
                character_bible=preliminary_character_bible,
                plot_timeline=preliminary_plot_timeline,
                full_text_readiness_report=full_text_readiness,
            )
            preliminary_global_story_control = preliminary_sanitized.sanitized_story_control
            preliminary_character_bible = preliminary_sanitized.sanitized_character_bible
            preliminary_plot_timeline = preliminary_sanitized.sanitized_plot_timeline
            initial_resolved_rules = self._resolve_and_save_business_rules(
                run_id=run_id,
                rules_bundle=rules_bundle,
                ingest_output=ingest_output,
                target_length=run.target_length,
                requested_target_length=run.requested_target_length,
                planning_mode=run.planning_mode,
                chosen_subgenre=chosen_subgenre,
                target_audience=target_audience,
            )
            project_evaluation = self._execute_node(
                run_id=run_id,
                node_name=NodeName.project_evaluator,
                payload=ProjectEvaluationInput(
                    manifest=ingest_output.manifest,
                    chapter_list=ingest_output.chapter_list,
                    ip_output=ip_output,
                    resolved_rules=initial_resolved_rules,
                    global_story_control=preliminary_global_story_control,
                    character_bible=preliminary_character_bible,
                    plot_timeline=preliminary_plot_timeline,
                    full_text_readiness_report=full_text_readiness,
                ),
            )
            effective_target_length = self._determine_effective_target_length_from_evaluation(run, project_evaluation)
            final_subgenre = self._determine_final_subgenre(
                chosen_subgenre=chosen_subgenre,
                initial_resolved_rules=initial_resolved_rules,
                project_evaluation=project_evaluation,
            )
            self.persistence.update_run_planning(
                run_id,
                target_length=effective_target_length,
                recommended_episode_count=project_evaluation.recommended_episode_count,
            )
            global_story_control = self._merge_global_story_control(
                run_id=run_id,
                initial_global_control=initial_global_control,
                ingest_output=ingest_output,
                ip_output=ip_output,
                chunk_index=chunk_index,
                chunk_bundle=chunk_bundle,
                effective_target_length=effective_target_length,
            )
            full_text_readiness = self._build_full_text_readiness_report(
                run_id=run_id,
                ingest_output=ingest_output,
                ip_output=ip_output,
                chunk_index=chunk_index,
                chunk_bundle=chunk_bundle,
                global_story_control=global_story_control,
            )
            character_bible = self._load_artifact_model(
                run_id,
                "character_bible.json",
                CharacterBibleArtifact,
            )
            plot_timeline = self._load_artifact_model(
                run_id,
                "plot_timeline.json",
                PlotTimelineArtifact,
            )
            sanitized_output = self._run_story_sanitizer(
                run_id=run_id,
                global_story_control=global_story_control,
                character_bible=character_bible,
                plot_timeline=plot_timeline,
                full_text_readiness_report=full_text_readiness,
            )
            global_story_control = sanitized_output.sanitized_story_control
            character_bible = sanitized_output.sanitized_character_bible
            plot_timeline = sanitized_output.sanitized_plot_timeline
            resolved_rules = self._resolve_and_save_business_rules(
                run_id=run_id,
                rules_bundle=rules_bundle,
                ingest_output=ingest_output,
                target_length=effective_target_length,
                requested_target_length=run.requested_target_length,
                planning_mode=run.planning_mode,
                chosen_subgenre=final_subgenre,
                target_audience=initial_resolved_rules.target_audience or None,
            )

            outputs: dict[str, Any] = {
                NodeName.novel_ingest.value: ingest_output,
                "rules_resolver": resolved_rules,
                "story_control": global_story_control,
                "full_text_readiness": full_text_readiness,
                NodeName.ip_decomposer.value: ip_output,
                NodeName.story_sanitizer.value: sanitized_output,
                NodeName.project_evaluator.value: project_evaluation,
            }

            if stop_after_node == NodeName.project_evaluator:
                self._finalize_success(run_id)
                return outputs

            if project_evaluation.go_no_go == "no_go":
                self._finalize_success(run_id)
                return outputs

            adaptation_output = self._execute_node(
                run_id=run_id,
                node_name=NodeName.commercial_adapter,
                payload=CommercialAdapterInput(
                    manifest=ingest_output.manifest,
                    ip_output=ip_output,
                    resolved_rules=resolved_rules,
                    project_evaluation=project_evaluation,
                    global_story_control=global_story_control,
                    character_bible=character_bible,
                    plot_timeline=plot_timeline,
                    full_text_readiness_report=full_text_readiness,
                ),
            )
            episode_output = self._execute_node(
                run_id=run_id,
                node_name=NodeName.episode_planner,
                payload=EpisodePlannerInput(
                    adaptation_strategy=adaptation_output.adaptation_strategy,
                    character_function_map=adaptation_output.character_function_map,
                    revenue_beat_plan=adaptation_output.revenue_beat_plan,
                    resolved_rules=resolved_rules,
                    global_story_control=global_story_control,
                    character_bible=character_bible,
                    plot_timeline=plot_timeline,
                    full_text_readiness_report=full_text_readiness,
                    target_length=effective_target_length,
                ),
            )

            outputs[NodeName.commercial_adapter.value] = adaptation_output
            outputs[NodeName.episode_planner.value] = episode_output

            if run.generate_scripts:
                script_batch_context = self._build_script_batch_context(
                    run_id=run_id,
                    global_story_control=global_story_control,
                    chunk_bundle=chunk_bundle,
                    episode_cards=episode_output.episode_cards[: self.settings.generate_script_count],
                    effective_target_length=effective_target_length,
                )
                script_output = self._execute_node(
                    run_id=run_id,
                    node_name=NodeName.script_writer,
                    payload=ScriptWriterInput(
                        episode_cards=episode_output.episode_cards[: self.settings.generate_script_count],
                        adaptation_strategy=adaptation_output.adaptation_strategy,
                        character_function_map=adaptation_output.character_function_map,
                        style_guide=self._build_script_style_guide(
                            resolved_rules=resolved_rules,
                            source_refs=adaptation_output.adaptation_strategy.source_refs,
                        ),
                        resolved_rules=resolved_rules,
                        global_story_control=global_story_control,
                        character_bible=character_bible,
                        plot_timeline=plot_timeline,
                        full_text_readiness_report=full_text_readiness,
                        script_batch_context=script_batch_context,
                    ),
                )
                qa_output = self._execute_node(
                    run_id=run_id,
                    node_name=NodeName.qa_growth,
                    payload=QAGrowthInput(
                        season_plan=episode_output.season_plan,
                        episode_cards=episode_output.episode_cards,
                        episode_scripts=script_output.episode_scripts,
                        adaptation_strategy=adaptation_output.adaptation_strategy,
                        resolved_rules=resolved_rules,
                    ),
                )
                outputs[NodeName.script_writer.value] = script_output
                outputs[NodeName.qa_growth.value] = qa_output

            self._finalize_success(run_id)
            return outputs
        except Exception as exc:
            self.persistence.update_run_status(
                run_id,
                RunStatus.failed,
                current_node=None,
                error_message=str(exc),
            )
            self._refresh_run_quality_state(run_id)
            self._save_run_summary(run_id)
            raise

    def rerun_node(self, run_id: str, node_name: NodeName, params: dict[str, Any] | None = None) -> dict[str, Any]:
        run = self.persistence.get_run(run_id)
        self.persistence.update_run_status(run_id, RunStatus.running, current_node=node_name.value)
        params = params or {}

        requested_target_length, planning_mode = self._resolve_planning_request(run, params)
        initial_target_length = (
            requested_target_length
            if isinstance(requested_target_length, int)
            else self.settings.default_target_length
        )
        self.persistence.update_run_planning(
            run_id,
            target_length=initial_target_length,
            planning_mode=planning_mode,
            requested_target_length=str(requested_target_length),
        )
        run = self.persistence.get_run(run_id)

        if node_name == NodeName.novel_ingest:
            return self.run_pipeline(run_id)

        ingest_output = self._load_output(run_id, NodeName.novel_ingest, NovelIngestOutput)
        initial_global_control = self._load_artifact_model(
            run_id,
            "initial_global_story_control.json",
            GlobalStoryControl,
            required=False,
        )
        if initial_global_control is None:
            initial_global_control = self._build_initial_global_control(run_id=run_id, ingest_output=ingest_output)
        rules_bundle = self.rules_loader.load_bundle()
        planning_changed = "target_length" in params or "planning_mode" in params

        ip_output = self._load_output(run_id, NodeName.ip_decomposer, IPDecompositionOutput)
        if node_name == NodeName.ip_decomposer:
            ip_output = self._execute_node(
                run_id=run_id,
                node_name=NodeName.ip_decomposer,
                payload=IPDecompositionInput(
                    manifest=ingest_output.manifest,
                    chapter_list=ingest_output.chapter_list,
                ),
            )
        chunk_index = self._load_artifact_model(
            run_id,
            "chapter_chunk_index.json",
            ChapterChunkIndex,
            required=False,
        )
        chunk_bundle = self._load_artifact_model(
            run_id,
            "chunk_extractions.json",
            ChunkExtractionBundle,
            required=False,
        )
        if chunk_index is None or chunk_bundle is None or node_name == NodeName.ip_decomposer:
            chunk_index, chunk_bundle = self._build_chunk_control_artifacts(
                run_id=run_id,
                ingest_output=ingest_output,
                ip_output=ip_output,
            )

        preliminary_global_story_control = self._merge_global_story_control(
            run_id=run_id,
            initial_global_control=initial_global_control,
            ingest_output=ingest_output,
            ip_output=ip_output,
            chunk_index=chunk_index,
            chunk_bundle=chunk_bundle,
            effective_target_length=initial_target_length,
        )
        preliminary_character_bible = self._load_artifact_model(
            run_id,
            "character_bible.json",
            CharacterBibleArtifact,
        )
        preliminary_plot_timeline = self._load_artifact_model(
            run_id,
            "plot_timeline.json",
            PlotTimelineArtifact,
        )
        full_text_readiness = self._build_full_text_readiness_report(
            run_id=run_id,
            ingest_output=ingest_output,
            ip_output=ip_output,
            chunk_index=chunk_index,
            chunk_bundle=chunk_bundle,
            global_story_control=preliminary_global_story_control,
        )
        self._ensure_full_text_readiness_or_stop(full_text_readiness)
        preliminary_sanitized = self._run_story_sanitizer(
            run_id=run_id,
            global_story_control=preliminary_global_story_control,
            character_bible=preliminary_character_bible,
            plot_timeline=preliminary_plot_timeline,
            full_text_readiness_report=full_text_readiness,
        )
        preliminary_global_story_control = preliminary_sanitized.sanitized_story_control
        preliminary_character_bible = preliminary_sanitized.sanitized_character_bible
        preliminary_plot_timeline = preliminary_sanitized.sanitized_plot_timeline

        initial_resolved_rules = self._resolve_and_save_business_rules(
            run_id=run_id,
            rules_bundle=rules_bundle,
            ingest_output=ingest_output,
            target_length=initial_target_length,
            requested_target_length=run.requested_target_length,
            planning_mode=run.planning_mode,
        )

        project_evaluation = self._load_output(run_id, NodeName.project_evaluator, ProjectEvaluationOutput, required=False)
        if node_name in {NodeName.ip_decomposer, NodeName.story_sanitizer, NodeName.project_evaluator} or project_evaluation is None:
            project_evaluation = self._execute_node(
                run_id=run_id,
                node_name=NodeName.project_evaluator,
                payload=ProjectEvaluationInput(
                    manifest=ingest_output.manifest,
                    chapter_list=ingest_output.chapter_list,
                    ip_output=ip_output,
                    resolved_rules=initial_resolved_rules,
                    global_story_control=preliminary_global_story_control,
                    character_bible=preliminary_character_bible,
                    plot_timeline=preliminary_plot_timeline,
                    full_text_readiness_report=full_text_readiness,
                ),
            )

        effective_target_length = self._determine_effective_target_length_from_evaluation(run, project_evaluation)
        final_subgenre = self._determine_final_subgenre(
            chosen_subgenre=params.get("chosen_subgenre"),
            initial_resolved_rules=initial_resolved_rules,
            project_evaluation=project_evaluation,
        )
        self.persistence.update_run_planning(
            run_id,
            target_length=effective_target_length,
            recommended_episode_count=project_evaluation.recommended_episode_count,
        )
        global_story_control = self._merge_global_story_control(
            run_id=run_id,
            initial_global_control=initial_global_control,
            ingest_output=ingest_output,
            ip_output=ip_output,
            chunk_index=chunk_index,
            chunk_bundle=chunk_bundle,
            effective_target_length=effective_target_length,
        )
        full_text_readiness = self._build_full_text_readiness_report(
            run_id=run_id,
            ingest_output=ingest_output,
            ip_output=ip_output,
            chunk_index=chunk_index,
            chunk_bundle=chunk_bundle,
            global_story_control=global_story_control,
        )
        character_bible = self._load_artifact_model(
            run_id,
            "character_bible.json",
            CharacterBibleArtifact,
        )
        plot_timeline = self._load_artifact_model(
            run_id,
            "plot_timeline.json",
            PlotTimelineArtifact,
        )
        sanitized_output = self._run_story_sanitizer(
            run_id=run_id,
            global_story_control=global_story_control,
            character_bible=character_bible,
            plot_timeline=plot_timeline,
            full_text_readiness_report=full_text_readiness,
        )
        global_story_control = sanitized_output.sanitized_story_control
        character_bible = sanitized_output.sanitized_character_bible
        plot_timeline = sanitized_output.sanitized_plot_timeline
        resolved_rules = self._resolve_and_save_business_rules(
            run_id=run_id,
            rules_bundle=rules_bundle,
            ingest_output=ingest_output,
            target_length=effective_target_length,
            requested_target_length=run.requested_target_length,
            planning_mode=run.planning_mode,
            chosen_subgenre=final_subgenre,
            target_audience=initial_resolved_rules.target_audience or None,
        )

        if project_evaluation.go_no_go == "no_go":
            self._finalize_success(run_id)
            return self.get_run_snapshot(run_id)

        adaptation_output = self._load_output(run_id, NodeName.commercial_adapter, CommercialAdapterOutput)
        if node_name in {NodeName.ip_decomposer, NodeName.story_sanitizer, NodeName.project_evaluator, NodeName.commercial_adapter} or planning_changed:
            adaptation_output = self._execute_node(
                run_id=run_id,
                node_name=NodeName.commercial_adapter,
                payload=CommercialAdapterInput(
                    manifest=ingest_output.manifest,
                    ip_output=ip_output,
                    resolved_rules=resolved_rules,
                    project_evaluation=project_evaluation,
                    global_story_control=global_story_control,
                    character_bible=character_bible,
                    plot_timeline=plot_timeline,
                    full_text_readiness_report=full_text_readiness,
                ),
            )

        episode_output = self._load_output(run_id, NodeName.episode_planner, EpisodePlannerOutput)
        if node_name in {NodeName.ip_decomposer, NodeName.story_sanitizer, NodeName.project_evaluator, NodeName.commercial_adapter, NodeName.episode_planner} or planning_changed:
            episode_output = self._execute_node(
                run_id=run_id,
                node_name=NodeName.episode_planner,
                payload=EpisodePlannerInput(
                    adaptation_strategy=adaptation_output.adaptation_strategy,
                    character_function_map=adaptation_output.character_function_map,
                    revenue_beat_plan=adaptation_output.revenue_beat_plan,
                    resolved_rules=resolved_rules,
                    global_story_control=global_story_control,
                    character_bible=character_bible,
                    plot_timeline=plot_timeline,
                    full_text_readiness_report=full_text_readiness,
                    target_length=effective_target_length,
                ),
            )

        script_output = self._load_output(run_id, NodeName.script_writer, ScriptWriterOutput, required=False)
        if node_name in {
            NodeName.script_writer,
            NodeName.episode_planner,
            NodeName.commercial_adapter,
            NodeName.project_evaluator,
            NodeName.story_sanitizer,
            NodeName.ip_decomposer,
        } or planning_changed:
            script_batch_context = self._build_script_batch_context(
                run_id=run_id,
                global_story_control=global_story_control,
                chunk_bundle=chunk_bundle,
                episode_cards=episode_output.episode_cards[: self.settings.generate_script_count],
                effective_target_length=effective_target_length,
            )
            script_output = self._execute_node(
                run_id=run_id,
                node_name=NodeName.script_writer,
                payload=ScriptWriterInput(
                    episode_cards=episode_output.episode_cards[: self.settings.generate_script_count],
                    adaptation_strategy=adaptation_output.adaptation_strategy,
                    character_function_map=adaptation_output.character_function_map,
                    style_guide=self._build_script_style_guide(
                        resolved_rules=resolved_rules,
                        source_refs=adaptation_output.adaptation_strategy.source_refs,
                    ),
                    resolved_rules=resolved_rules,
                    global_story_control=global_story_control,
                    character_bible=character_bible,
                    plot_timeline=plot_timeline,
                    full_text_readiness_report=full_text_readiness,
                    script_batch_context=script_batch_context,
                ),
            )

        if node_name in {
            NodeName.qa_growth,
            NodeName.script_writer,
            NodeName.episode_planner,
            NodeName.commercial_adapter,
            NodeName.project_evaluator,
            NodeName.story_sanitizer,
            NodeName.ip_decomposer,
        } or planning_changed:
            self._execute_node(
                run_id=run_id,
                node_name=NodeName.qa_growth,
                payload=QAGrowthInput(
                    season_plan=episode_output.season_plan,
                    episode_cards=episode_output.episode_cards,
                    episode_scripts=(script_output or self._load_output(run_id, NodeName.script_writer, ScriptWriterOutput)).episode_scripts,
                    adaptation_strategy=adaptation_output.adaptation_strategy,
                    resolved_rules=resolved_rules,
                ),
            )

        self._finalize_success(run_id)
        return self.get_run_snapshot(run_id)

    def get_run_snapshot(self, run_id: str) -> dict[str, Any]:
        return {
            "run": self.persistence.get_run(run_id),
            "traces": self.persistence.list_traces(run_id),
            "outputs": self.persistence.list_artifacts(run_id),
        }

    def _execute_node(self, *, run_id: str, node_name: NodeName, payload: Any) -> Any:
        agent = self.agents[node_name]
        run = self.persistence.get_run(run_id)
        self.persistence.update_run_status(run_id, RunStatus.running, current_node=node_name.value)
        input_payload = payload.model_dump(mode="json")
        artifact_name = f"{node_name.value}.json"

        for attempt in range(self.settings.max_retries + 1):
            started_at = utc_now()
            timer_start = perf_counter()
            selected_model_name = agent.model_id
            agent.openai_client.reset_call_tracking()
            try:
                result = agent.run(payload)
                duration_ms = int((perf_counter() - timer_start) * 1000)
                execution_audit = self._build_execution_audit(
                    node_name=node_name,
                    payload=payload,
                    result=result,
                    selected_model_name=selected_model_name,
                    actual_model_id=agent.openai_client.get_last_call_record().actual_model_id,
                    actual_model_called=agent.openai_client.get_last_call_record().actual_model_called,
                    token_usage=agent.openai_client.get_last_call_record().token_usage,
                )
                token_usage = execution_audit["token_usage"]
                trace = build_trace_record(
                    trace_id=run.trace_id,
                    run_id=run_id,
                    node_name=node_name.value,
                    status=RunStatus.completed,
                    started_at=started_at,
                    finished_at=utc_now(),
                    duration_ms=duration_ms,
                    model_id=execution_audit["actual_model_id"] or selected_model_name,
                    selected_model_name=selected_model_name,
                    actual_model_called=execution_audit["actual_model_called"],
                    actual_model_id=execution_audit["actual_model_id"],
                    generation_mode=execution_audit["generation_mode"],
                    prompt_version=agent.prompt_version,
                    retry_count=attempt,
                    validation_ok=True,
                    token_usage=token_usage,
                    fallback_occurred=execution_audit["fallback_occurred"],
                    processing_scope=execution_audit["processing_scope"],
                    full_text_processing_status=execution_audit["full_text_processing_status"],
                )
                self.persistence.save_trace(trace)
                output_payload = result.model_dump(mode="json")
                self.persistence.save_agent_output(
                    run_id=run_id,
                    node_name=node_name.value,
                    artifact_name=artifact_name,
                    status=RunStatus.completed.value,
                    model_id=execution_audit["actual_model_id"] or selected_model_name,
                    selected_model_name=selected_model_name,
                    actual_model_called=execution_audit["actual_model_called"],
                    actual_model_id=execution_audit["actual_model_id"],
                    generation_mode=execution_audit["generation_mode"],
                    prompt_version=agent.prompt_version,
                    retry_count=attempt,
                    duration_ms=duration_ms,
                    validation_ok=True,
                    input_payload=input_payload,
                    output_payload=output_payload,
                    token_usage=token_usage,
                    fallback_occurred=execution_audit["fallback_occurred"],
                    processing_scope=execution_audit["processing_scope"],
                    full_text_processing_status=execution_audit["full_text_processing_status"],
                )
                self._save_json_artifact(
                    run_id=run_id,
                    node_name=node_name.value,
                    artifact_name=artifact_name,
                    payload=output_payload,
                )
                if node_name == NodeName.novel_ingest:
                    self.persistence.update_novel_manifest(result.manifest.novel_id, result.manifest)
                    self.persistence.replace_chapters(result.manifest.novel_id, result.chapter_list)
                return result
            except Exception as exc:
                duration_ms = int((perf_counter() - timer_start) * 1000)
                failed_audit = self._build_failed_execution_audit(
                    node_name=node_name,
                    payload=payload,
                    selected_model_name=selected_model_name,
                    actual_model_id=agent.openai_client.get_last_call_record().actual_model_id,
                    actual_model_called=agent.openai_client.get_last_call_record().actual_model_called,
                    token_usage=agent.openai_client.get_last_call_record().token_usage,
                )
                trace = build_trace_record(
                    trace_id=run.trace_id,
                    run_id=run_id,
                    node_name=node_name.value,
                    status=RunStatus.failed,
                    started_at=started_at,
                    finished_at=utc_now(),
                    duration_ms=duration_ms,
                    model_id=failed_audit["actual_model_id"] or selected_model_name,
                    selected_model_name=selected_model_name,
                    actual_model_called=failed_audit["actual_model_called"],
                    actual_model_id=failed_audit["actual_model_id"],
                    generation_mode=failed_audit["generation_mode"],
                    prompt_version=agent.prompt_version,
                    retry_count=attempt,
                    validation_ok=False,
                    token_usage=failed_audit["token_usage"],
                    fallback_occurred=failed_audit["fallback_occurred"],
                    processing_scope=failed_audit["processing_scope"],
                    full_text_processing_status=failed_audit["full_text_processing_status"],
                    error_message=str(exc),
                )
                self.persistence.save_trace(trace)
                if attempt >= self.settings.max_retries:
                    self.persistence.save_agent_output(
                        run_id=run_id,
                        node_name=node_name.value,
                        artifact_name=artifact_name,
                        status=RunStatus.failed.value,
                        model_id=failed_audit["actual_model_id"] or selected_model_name,
                        selected_model_name=selected_model_name,
                        actual_model_called=failed_audit["actual_model_called"],
                        actual_model_id=failed_audit["actual_model_id"],
                        generation_mode=failed_audit["generation_mode"],
                        prompt_version=agent.prompt_version,
                        retry_count=attempt,
                        duration_ms=duration_ms,
                        validation_ok=False,
                        input_payload=input_payload,
                        output_payload={},
                        token_usage=failed_audit["token_usage"],
                        fallback_occurred=failed_audit["fallback_occurred"],
                        processing_scope=failed_audit["processing_scope"],
                        full_text_processing_status=failed_audit["full_text_processing_status"],
                        error_context={"error": str(exc)},
                    )
                    raise
        raise RuntimeError(f"Node execution exhausted retries: {node_name.value}")

    def _build_execution_audit(
        self,
        *,
        node_name: NodeName,
        payload: Any,
        result: Any,
        selected_model_name: str,
        actual_model_id: str | None,
        actual_model_called: bool,
        token_usage: TokenUsage,
    ) -> dict[str, Any]:
        trace_values = self._extract_rule_trace_values(result)
        generation_mode = self._resolve_generation_mode(node_name, trace_values)
        fallback_occurred = generation_mode == GenerationMode.model_fallback_to_heuristic
        return {
            "selected_model_name": selected_model_name,
            "actual_model_called": actual_model_called,
            "actual_model_id": actual_model_id,
            "generation_mode": generation_mode,
            "token_usage": token_usage,
            "fallback_occurred": fallback_occurred,
            "processing_scope": self._resolve_processing_scope(
                node_name=node_name,
                payload=payload,
                result=result,
            ),
            "full_text_processing_status": self._resolve_full_text_processing_status(
                node_name=node_name,
                payload=payload,
                result=result,
            ),
        }

    def _build_failed_execution_audit(
        self,
        *,
        node_name: NodeName,
        payload: Any,
        selected_model_name: str,
        actual_model_id: str | None,
        actual_model_called: bool,
        token_usage: TokenUsage,
    ) -> dict[str, Any]:
        generation_mode = (
            GenerationMode.model
            if self._configured_generation_mode(node_name) == "model"
            else GenerationMode.heuristic
        )
        return {
            "selected_model_name": selected_model_name,
            "actual_model_called": actual_model_called,
            "actual_model_id": actual_model_id,
            "generation_mode": generation_mode,
            "token_usage": token_usage,
            "fallback_occurred": False,
            "processing_scope": self._resolve_processing_scope(
                node_name=node_name,
                payload=payload,
                result=None,
            ),
            "full_text_processing_status": self._resolve_full_text_processing_status(
                node_name=node_name,
                payload=payload,
                result=None,
            ),
        }

    @staticmethod
    def _extract_rule_trace_values(result: Any) -> dict[str, str]:
        values: dict[str, str] = {}
        for item in getattr(result, "rule_trace", []) or []:
            if not isinstance(item, str) or "=" not in item:
                continue
            key, value = item.split("=", 1)
            values[key.strip()] = value.strip()
        return values

    def _resolve_generation_mode(self, node_name: NodeName, trace_values: dict[str, str]) -> GenerationMode:
        fallback_sources = [
            trace_values.get("decompose_source"),
            trace_values.get("evaluation_source"),
            trace_values.get("sanitizer_source"),
            trace_values.get("strategy_source"),
            trace_values.get("plan_source"),
            trace_values.get("script_source"),
            trace_values.get("qa_source"),
        ]
        if any(value and value.startswith("heuristic_fallback") for value in fallback_sources):
            return GenerationMode.model_fallback_to_heuristic

        generation_mode = trace_values.get("generation_mode")
        if generation_mode == "model":
            return GenerationMode.model
        if generation_mode == "heuristic":
            return GenerationMode.heuristic

        configured_mode = self._configured_generation_mode(node_name)
        return GenerationMode.model if configured_mode == "model" else GenerationMode.heuristic

    def _configured_generation_mode(self, node_name: NodeName) -> str:
        if node_name == NodeName.ip_decomposer:
            return self.settings.ip_decomposer_generation_mode
        if node_name == NodeName.project_evaluator:
            return self.settings.project_evaluator_generation_mode
        if node_name == NodeName.story_sanitizer:
            return self.settings.story_sanitizer_generation_mode
        if node_name == NodeName.commercial_adapter:
            return self.settings.commercial_adapter_generation_mode
        if node_name == NodeName.episode_planner:
            return self.settings.episode_planner_generation_mode
        if node_name == NodeName.script_writer:
            return self.settings.script_writer_generation_mode
        if node_name == NodeName.qa_growth:
            return self.settings.qa_growth_generation_mode
        return "heuristic"

    @staticmethod
    def _resolve_processing_scope(
        *,
        node_name: NodeName,
        payload: Any,
        result: Any | None,
    ) -> str:
        if node_name == NodeName.novel_ingest:
            manifest = getattr(result, "manifest", None)
            if manifest is None:
                return "full_text"
            return f"full_text {manifest.total_chapters} chapters / {manifest.total_chars} chars"

        if node_name == NodeName.ip_decomposer:
            chapter_count = (
                getattr(result, "total_chapter_count", 0)
                or getattr(getattr(payload, "manifest", None), "total_chapters", 0)
            )
            chunk_count = getattr(result, "chunk_count", 0)
            chapter_range = getattr(result, "covered_chapter_range", "") or "-"
            coverage = "full_text_complete" if getattr(result, "full_text_coverage_complete", False) else "partial"
            merge_state = "merge_stable" if getattr(result, "global_merge_stable", False) else "merge_pending"
            return f"full_text {chapter_count} chapters / {chunk_count} chunks / range {chapter_range} / {coverage} / {merge_state}"

        if node_name == NodeName.story_sanitizer:
            global_control = getattr(payload, "global_story_control", None)
            if global_control is None:
                return "sanitizer"
            cleaned_count = getattr(result, "cleaned_text_count", 0) if result is not None else 0
            gate_state = "sanitizer_passed" if getattr(result, "sanitizer_gate_passed", False) else "sanitizer_review"
            return (
                f"full_text {global_control.total_chapters} chapters / {global_control.total_chunks} chunks"
                f" / range {global_control.covered_chapter_range or '-'} / cleaned {cleaned_count} fields / {gate_state}"
            )

        if node_name == NodeName.project_evaluator:
            global_control = getattr(payload, "global_story_control", None)
            if global_control is not None:
                return (
                    f"sanitized_control / {global_control.total_chapters} chapters / {global_control.total_chunks} chunks"
                    f" / range {global_control.covered_chapter_range or '-'}"
                )
            return "structure_evaluation"

        global_control = getattr(payload, "global_story_control", None)
        if node_name in {NodeName.commercial_adapter, NodeName.episode_planner}:
            if global_control is None:
                return "global_control"
            stage_name = "sanitized_control" if getattr(global_control, "control_stage", None) == "sanitized" else "merged_control"
            return (
                f"{stage_name} / {global_control.total_chapters} chapters / {global_control.total_chunks} chunks"
                f" / range {global_control.covered_chapter_range or '-'}"
            )

        if node_name == NodeName.script_writer:
            batch_context = getattr(payload, "script_batch_context", None)
            if batch_context is None or global_control is None:
                return "current_batch"
            return (
                f"batch {batch_context.episode_start}-{batch_context.episode_end}"
                f" / global {global_control.total_chunks} chunks"
                f" / evidence {len(batch_context.current_batch_chapter_evidence)} items"
            )

        if node_name == NodeName.qa_growth:
            episode_cards = getattr(payload, "episode_cards", None) or []
            episode_scripts = getattr(payload, "episode_scripts", None) or []
            return f"season {len(episode_cards)} episode_cards + first_{len(episode_scripts)} episode_scripts"

        return "unknown"

    def _resolve_full_text_processing_status(
        self,
        *,
        node_name: NodeName,
        payload: Any,
        result: Any | None,
    ) -> FullTextProcessingStatus:
        if node_name == NodeName.novel_ingest:
            return FullTextProcessingStatus.complete
        if node_name == NodeName.ip_decomposer:
            if result is not None and getattr(result, "full_text_coverage_complete", False) and getattr(result, "global_merge_stable", False):
                return FullTextProcessingStatus.complete
            if result is not None and (
                getattr(result, "covered_chapter_count", 0) > 0 or getattr(result, "chunk_count", 0) > 0
            ):
                return FullTextProcessingStatus.partial
            return FullTextProcessingStatus.not_completed
        if node_name == NodeName.story_sanitizer:
            global_control = getattr(payload, "global_story_control", None)
            if (
                global_control is not None
                and global_control.full_text_coverage_complete
                and global_control.global_merge_stable
                and result is not None
                and getattr(result, "sanitizer_gate_passed", False)
            ):
                return FullTextProcessingStatus.complete
            if global_control is not None and (
                global_control.covered_chapter_count > 0 or global_control.covered_chunk_count > 0
            ):
                return FullTextProcessingStatus.partial
            return FullTextProcessingStatus.not_completed
        if node_name == NodeName.project_evaluator:
            ip_output = getattr(payload, "ip_output", None)
            if ip_output is not None and ip_output.full_text_coverage_complete and ip_output.global_merge_stable:
                return FullTextProcessingStatus.complete
            if ip_output is not None and (ip_output.covered_chapter_count > 0 or ip_output.chunk_count > 0):
                return FullTextProcessingStatus.partial
            return FullTextProcessingStatus.not_completed

        global_control = getattr(payload, "global_story_control", None)
        if node_name in {NodeName.commercial_adapter, NodeName.episode_planner}:
            if global_control is None or getattr(global_control, "control_stage", None) not in {"merged", "sanitized"}:
                return FullTextProcessingStatus.not_completed
            if global_control.full_text_coverage_complete and global_control.global_merge_stable:
                return FullTextProcessingStatus.complete
            return FullTextProcessingStatus.partial

        if node_name == NodeName.script_writer:
            batch_context = getattr(payload, "script_batch_context", None)
            if (
                global_control is not None
                and getattr(global_control, "control_stage", None) in {"merged", "sanitized"}
                and batch_context is not None
                and getattr(batch_context, "current_batch_chapter_evidence", None)
            ):
                if global_control.full_text_coverage_complete and global_control.global_merge_stable:
                    return FullTextProcessingStatus.complete
                return FullTextProcessingStatus.partial
            return FullTextProcessingStatus.not_completed

        if node_name == NodeName.qa_growth:
            if result is not None and getattr(payload, "episode_cards", None) and getattr(payload, "episode_scripts", None):
                return FullTextProcessingStatus.complete
            return FullTextProcessingStatus.not_completed

        return FullTextProcessingStatus.not_completed


    def _load_output(self, run_id: str, node_name: NodeName, model: type[Any], required: bool = True) -> Any:
        payload = self.persistence.get_latest_agent_output(run_id, node_name.value)
        if payload is None:
            if required:
                raise KeyError(f"Missing upstream output for {node_name.value}")
            return None
        return model(**payload)

    def _load_artifact_model(
        self,
        run_id: str,
        artifact_name: str,
        model: type[Any],
        *,
        required: bool = True,
    ) -> Any:
        try:
            artifact = self.persistence.get_artifact(run_id, artifact_name)
        except KeyError:
            if required:
                raise
            return None
        return model(**artifact.content)

    def _resolve_and_save_business_rules(
        self,
        *,
        run_id: str,
        rules_bundle: Any,
        ingest_output: NovelIngestOutput,
        target_length: int,
        requested_target_length: int | str,
        planning_mode: PlanningMode,
        chosen_subgenre: str | None = None,
        target_audience: str | None = None,
    ) -> ResolvedBusinessRules:
        resolved_rules = self.rules_resolver.resolve(
            rules_bundle,
            RulesResolutionInput(
                target_length=target_length,
                requested_target_length=normalize_requested_target_length(requested_target_length) or "auto",
                planning_mode=planning_mode,
                chosen_subgenre=chosen_subgenre,
                target_audience=target_audience,
                genre_candidates=ingest_output.manifest.genre_candidates,
            ),
        )
        self._save_json_artifact(
            run_id=run_id,
            node_name="rules_resolver",
            artifact_name="resolved_business_rules.json",
            payload=resolved_rules.model_dump(mode="json"),
        )
        return resolved_rules

    def _build_initial_global_control(
        self,
        *,
        run_id: str,
        ingest_output: NovelIngestOutput,
    ) -> GlobalStoryControl:
        initial_control = self.story_control_service.build_initial_global_control(
            manifest=ingest_output.manifest,
            chapter_list=ingest_output.chapter_list,
        )
        self._save_json_artifact(
            run_id=run_id,
            node_name="story_control",
            artifact_name="initial_global_story_control.json",
            payload=initial_control.model_dump(mode="json"),
        )
        return initial_control

    def _build_chunk_control_artifacts(
        self,
        *,
        run_id: str,
        ingest_output: NovelIngestOutput,
        ip_output: IPDecompositionOutput,
    ) -> tuple[ChapterChunkIndex, ChunkExtractionBundle]:
        chunk_index = self.story_control_service.build_chapter_chunk_index(ingest_output.chapter_list)
        chunk_bundle = self.story_control_service.extract_chunk_updates(
            chunk_index=chunk_index,
            chapter_list=ingest_output.chapter_list,
            ip_output=ip_output,
        )
        self._save_json_artifact(
            run_id=run_id,
            node_name="story_control",
            artifact_name="chapter_chunk_index.json",
            payload=chunk_index.model_dump(mode="json"),
        )
        self._save_json_artifact(
            run_id=run_id,
            node_name="story_control",
            artifact_name="chunk_extractions.json",
            payload=chunk_bundle.model_dump(mode="json"),
        )
        return chunk_index, chunk_bundle

    def _merge_global_story_control(
        self,
        *,
        run_id: str,
        initial_global_control: GlobalStoryControl,
        ingest_output: NovelIngestOutput,
        ip_output: IPDecompositionOutput,
        chunk_index: ChapterChunkIndex,
        chunk_bundle: ChunkExtractionBundle,
        effective_target_length: int,
    ) -> GlobalStoryControl:
        merged_control = self.story_control_service.merge_global_control(
            initial_control=initial_global_control,
            manifest=ingest_output.manifest,
            ip_output=ip_output,
            chunk_index=chunk_index,
            chunk_bundle=chunk_bundle,
            effective_episode_count=effective_target_length,
        )
        self._save_json_artifact(
            run_id=run_id,
            node_name="story_control",
            artifact_name="global_story_control.json",
            payload=merged_control.model_dump(mode="json"),
        )
        character_bible_artifact = self.story_control_service.build_character_bible_artifact(
            global_control=merged_control,
        )
        self._save_json_artifact(
            run_id=run_id,
            node_name="story_control",
            artifact_name="character_bible.json",
            payload=character_bible_artifact.model_dump(mode="json"),
        )
        plot_timeline_artifact = self.story_control_service.build_plot_timeline_artifact(
            manifest=ingest_output.manifest,
            ip_output=ip_output,
            global_control=merged_control,
        )
        self._save_json_artifact(
            run_id=run_id,
            node_name="story_control",
            artifact_name="plot_timeline.json",
            payload=plot_timeline_artifact.model_dump(mode="json"),
        )
        return merged_control

    def _build_full_text_readiness_report(
        self,
        *,
        run_id: str,
        ingest_output: NovelIngestOutput,
        ip_output: IPDecompositionOutput,
        chunk_index: ChapterChunkIndex,
        chunk_bundle: ChunkExtractionBundle,
        global_story_control: GlobalStoryControl,
    ) -> FullTextReadinessReport:
        report = self.story_control_service.build_full_text_readiness_report(
            manifest=ingest_output.manifest,
            ip_output=ip_output,
            chunk_index=chunk_index,
            chunk_bundle=chunk_bundle,
            global_control=global_story_control,
        )
        self._save_json_artifact(
            run_id=run_id,
            node_name="story_control",
            artifact_name="full_text_readiness_report.json",
            payload=report.model_dump(mode="json"),
        )
        return report

    def _run_story_sanitizer(
        self,
        *,
        run_id: str,
        global_story_control: GlobalStoryControl,
        character_bible: CharacterBibleArtifact,
        plot_timeline: PlotTimelineArtifact,
        full_text_readiness_report: FullTextReadinessReport,
    ) -> StorySanitizerOutput:
        sanitized_output = self._execute_node(
            run_id=run_id,
            node_name=NodeName.story_sanitizer,
            payload=StorySanitizerInput(
                global_story_control=global_story_control,
                character_bible=character_bible,
                plot_timeline=plot_timeline,
                full_text_readiness_report=full_text_readiness_report,
            ),
        )
        self._save_json_artifact(
            run_id=run_id,
            node_name=NodeName.story_sanitizer.value,
            artifact_name="sanitized_story_control.json",
            payload=sanitized_output.sanitized_story_control.model_dump(mode="json"),
        )
        self._save_json_artifact(
            run_id=run_id,
            node_name=NodeName.story_sanitizer.value,
            artifact_name="sanitized_character_bible.json",
            payload=sanitized_output.sanitized_character_bible.model_dump(mode="json"),
        )
        self._save_json_artifact(
            run_id=run_id,
            node_name=NodeName.story_sanitizer.value,
            artifact_name="sanitized_plot_timeline.json",
            payload=sanitized_output.sanitized_plot_timeline.model_dump(mode="json"),
        )
        self._save_json_artifact(
            run_id=run_id,
            node_name=NodeName.story_sanitizer.value,
            artifact_name="reveal_plan.json",
            payload=sanitized_output.reveal_plan.model_dump(mode="json"),
        )
        return sanitized_output

    @staticmethod
    def _ensure_full_text_readiness_or_stop(report: FullTextReadinessReport) -> None:
        if report.gate_passed:
            return
        issue_message = "；".join(report.gate_issues[:6]) or "全文理解链未通过"
        raise RuntimeError(f"全文理解链未通过：{issue_message}")

    def _build_script_batch_context(
        self,
        *,
        run_id: str,
        global_story_control: GlobalStoryControl,
        chunk_bundle: ChunkExtractionBundle,
        episode_cards: list[Any],
        effective_target_length: int,
    ) -> ScriptBatchContext:
        episode_start = episode_cards[0].episode_no
        episode_end = episode_cards[-1].episode_no
        previous_batch_summary = BatchContinuitySummary(
            batch_id="batch_00",
            episode_range="0-0",
            continuity_summary="当前是首批剧本写作，无上一批连续性摘要，直接承接全局开篇控制。",
            carry_forward_relationships=[],
            carry_forward_secrets=[],
            unresolved_threads=[],
            source_refs=[],
        )
        batch_context = self.story_control_service.build_script_batch_context(
            global_control=global_story_control,
            chunk_bundle=chunk_bundle,
            episode_start=episode_start,
            episode_end=episode_end,
            effective_episode_count=effective_target_length,
            previous_batch_continuity=previous_batch_summary,
        )
        self._save_json_artifact(
            run_id=run_id,
            node_name="story_control",
            artifact_name=f"script_batch_context_{episode_start:02d}_{episode_end:02d}.json",
            payload=batch_context.model_dump(mode="json"),
        )
        return batch_context

    def _resolve_planning_request(
        self,
        current_run: Any,
        params: dict[str, Any],
    ) -> tuple[int | str, PlanningMode]:
        target_length = params.get("target_length", current_run.requested_target_length)
        planning_mode = params.get("planning_mode", current_run.planning_mode)
        return resolve_planning_mode(target_length, planning_mode)

    def _determine_effective_target_length_from_evaluation(
        self,
        run: Any,
        project_evaluation: ProjectEvaluationOutput,
    ) -> int:
        if run.planning_mode == PlanningMode.manual:
            requested = normalize_requested_target_length(run.requested_target_length)
            if isinstance(requested, int):
                return requested
        return project_evaluation.recommended_episode_count

    def _determine_final_subgenre(
        self,
        *,
        chosen_subgenre: str | None,
        initial_resolved_rules: ResolvedBusinessRules,
        project_evaluation: ProjectEvaluationOutput,
    ) -> str:
        if chosen_subgenre:
            return chosen_subgenre
        return project_evaluation.recommended_subgenre or initial_resolved_rules.chosen_subgenre

    def _save_json_artifact(
        self,
        *,
        run_id: str,
        node_name: str,
        artifact_name: str,
        payload: dict[str, Any],
    ) -> None:
        artifact_path = self.storage.save_json_artifact(run_id, artifact_name, payload)
        self.persistence.save_artifact(
            run_id=run_id,
            node_name=node_name,
            artifact_name=artifact_name,
            artifact_format="json",
            content_type="application/json",
            content=json.dumps(payload, ensure_ascii=False, indent=2),
            stored_path=str(artifact_path),
        )

    def _build_script_style_guide(
        self,
        *,
        resolved_rules: ResolvedBusinessRules,
        source_refs: list[str],
    ) -> StyleGuide:
        tone_rule = resolved_rules.style_guide.tone_by_subgenre.get(resolved_rules.chosen_subgenre)
        tone = " / ".join(tone_rule.tone) if tone_rule else resolved_rules.chosen_subgenre
        dialogue_rules = [
            f"平均每句不超过 {resolved_rules.style_guide.dialogue_rules.max_avg_chars_per_line} 字",
            *resolved_rules.style_guide.dialogue_rules.prefer[:2],
            "每集要有有刺短句",
        ]
        pacing_rules = [
            f"优先 {resolved_rules.style_guide.scene_rules.preferred_core_character_count}-{resolved_rules.style_guide.scene_rules.max_core_character_count} 人冲突场",
            "按 EpisodeCard 推进",
            "场尾尽量留钩子",
        ]
        return StyleGuide(
            tone=tone,
            dialogue_rules=dialogue_rules,
            pacing_rules=pacing_rules,
            source_refs=source_refs,
        )

    def _finalize_success(self, run_id: str) -> None:
        self.persistence.update_run_status(run_id, RunStatus.completed, current_node=None)
        self._refresh_run_quality_state(run_id)
        self._save_run_summary(run_id)

    def _refresh_run_quality_state(self, run_id: str) -> None:
        run = self.persistence.get_run(run_id)
        traces = self.persistence.list_traces(run_id)
        readiness_report = self._load_artifact_model(
            run_id,
            "full_text_readiness_report.json",
            FullTextReadinessReport,
            required=False,
        )
        full_text_processing_status = self._aggregate_full_text_processing_status(
            traces,
            readiness_report=readiness_report,
        )
        actual_model_called = any(trace.actual_model_called for trace in traces)

        requested_quality = requested_run_quality_level(run.run_mode)
        quality_gate_issues: list[str] = []
        critical_nodes = [NodeName.commercial_adapter.value, NodeName.episode_planner.value]
        if run.generate_scripts:
            critical_nodes.extend([NodeName.script_writer.value, NodeName.qa_growth.value])

        if requested_quality == RunQualityLevel.production_run:
            if readiness_report is None or not readiness_report.gate_passed:
                quality_gate_issues.append("全文理解链未通过")
            if full_text_processing_status != FullTextProcessingStatus.complete:
                quality_gate_issues.append("全文逐块处理未完成")
            for node_name in critical_nodes:
                trace = next((item for item in traces if item.node_name == node_name), None)
                if trace is None:
                    quality_gate_issues.append(f"{node_name} 未完成")
                    continue
                if not trace.actual_model_called:
                    quality_gate_issues.append(f"{node_name} 未真实调用模型")
                if trace.token_usage.total_tokens <= 0:
                    quality_gate_issues.append(f"{node_name} token 使用量为 0")
                if trace.fallback_occurred or trace.generation_mode != GenerationMode.model:
                    quality_gate_issues.append(f"{node_name} 存在 heuristic 或 fallback")

            quality_gate_passed = run.status == RunStatus.completed and not quality_gate_issues
            run_quality_level = (
                RunQualityLevel.production_run
                if quality_gate_passed
                else RunQualityLevel.preview_run
            )
            quality_gate_message = (
                "达到正式生产标准。"
                if quality_gate_passed
                else f"不合格正式运行：{'；'.join(quality_gate_issues[:6])}"
            )
        else:
            quality_gate_passed = readiness_report.gate_passed if readiness_report is not None else True
            run_quality_level = RunQualityLevel.preview_run
            preview_reasons: list[str] = []
            if readiness_report is not None and not readiness_report.gate_passed:
                preview_reasons.append("全文理解链未通过")
            if full_text_processing_status != FullTextProcessingStatus.complete:
                preview_reasons.append("全文处理未完整")
            if not actual_model_called:
                preview_reasons.append("未真实调用模型")
            if any(trace.fallback_occurred for trace in traces):
                preview_reasons.append("存在 fallback")
            if run.run_mode == RunMode.evaluate_only:
                preview_reasons.insert(0, "当前为仅评估运行")
            quality_gate_message = (
                f"当前为快速预览：{'；'.join(preview_reasons[:4])}"
                if preview_reasons
                else "当前为快速预览。"
            )

        self.persistence.update_run_quality(
            run_id,
            actual_model_called=actual_model_called,
            full_text_processing_status=full_text_processing_status,
            run_quality_level=run_quality_level,
            quality_gate_passed=quality_gate_passed,
            quality_gate_message=quality_gate_message,
        )

    @staticmethod
    def _aggregate_full_text_processing_status(
        traces: list[Any],
        *,
        readiness_report: FullTextReadinessReport | None = None,
    ) -> FullTextProcessingStatus:
        if readiness_report is not None:
            if (
                readiness_report.gate_passed
                and readiness_report.full_text_coverage_complete
                and readiness_report.global_merge_stable
            ):
                return FullTextProcessingStatus.complete
            if readiness_report.covered_chapter_count > 0 or readiness_report.extracted_chunk_count > 0:
                return FullTextProcessingStatus.partial
            return FullTextProcessingStatus.not_completed
        statuses = [trace.full_text_processing_status for trace in traces]
        if statuses and all(status == FullTextProcessingStatus.complete for status in statuses):
            return FullTextProcessingStatus.complete
        if any(status in {FullTextProcessingStatus.complete, FullTextProcessingStatus.partial} for status in statuses):
            return FullTextProcessingStatus.partial
        return FullTextProcessingStatus.not_completed

    def _save_run_summary(self, run_id: str) -> None:
        run = self.persistence.get_run(run_id)
        traces = self.persistence.list_traces(run_id)
        artifacts = self.persistence.list_artifacts(run_id)
        lines = [
            f"# Run Summary: {run_id}",
            "",
            f"- novel_id: {run.novel_id}",
            f"- trace_id: {run.trace_id}",
            f"- status: {run.status}",
            f"- planning_mode: {run.planning_mode}",
            f"- requested_target_length: {run.requested_target_length}",
            f"- recommended_episode_count: {run.recommended_episode_count}",
            f"- target_length: {run.target_length}",
            f"- selected_model_name: {run.selected_model_name}",
            f"- actual_model_called: {run.actual_model_called}",
            f"- full_text_processing_status: {run.full_text_processing_status}",
            f"- run_quality_level: {run.run_quality_level}",
            f"- quality_gate_passed: {run.quality_gate_passed}",
            f"- quality_gate_message: {run.quality_gate_message or '-'}",
            f"- artifacts: {len(artifacts)}",
            "",
            "## Nodes",
        ]
        lines.extend(
            [
                (
                    f"- {trace.node_name}: {trace.status} ({trace.duration_ms}ms)"
                    f" | selected_model_name={trace.selected_model_name or '-'}"
                    f" | actual_model_called={trace.actual_model_called}"
                    f" | actual_model_id={trace.actual_model_id or '-'}"
                    f" | generation_mode={trace.generation_mode}"
                    f" | token_usage={trace.token_usage.total_tokens}"
                    f" | fallback_occurred={trace.fallback_occurred}"
                    f" | processing_scope={trace.processing_scope}"
                    f" | full_text_processing_status={trace.full_text_processing_status}"
                )
                for trace in traces
            ]
        )
        content = "\n".join(lines)
        artifact_path = self.storage.save_text_artifact(run_id, "run_summary.md", content)
        self.persistence.save_artifact(
            run_id=run_id,
            node_name="orchestrator",
            artifact_name="run_summary.md",
            artifact_format="markdown",
            content_type="text/markdown",
            content=content,
            stored_path=str(artifact_path),
        )
