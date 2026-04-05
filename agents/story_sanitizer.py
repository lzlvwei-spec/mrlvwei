from __future__ import annotations

from agents.base import BaseAgent
from schemas.common import NodeName
from schemas.control import (
    CharacterBibleArtifact,
    GlobalStoryControl,
    PlotTimelineArtifact,
    RevealPlanArtifact,
    StorySanitizerInput,
    StorySanitizerOutput,
)
from services.story_sanitizer import StorySanitizerService


class StorySanitizerAgent(BaseAgent):
    node_name = NodeName.story_sanitizer
    prompt_filename = "story_sanitizer.md"
    response_model = StorySanitizerOutput

    def __init__(self, settings=None) -> None:
        super().__init__(settings)
        self.story_sanitizer = StorySanitizerService()

    def run(self, payload: StorySanitizerInput) -> StorySanitizerOutput:
        heuristic_output = self.story_sanitizer.sanitize(payload)
        resolved_output, sanitizer_source = self._resolve_output(payload, heuristic_output)
        return StorySanitizerOutput(
            sanitized_story_control=resolved_output.sanitized_story_control,
            sanitized_character_bible=resolved_output.sanitized_character_bible,
            sanitized_plot_timeline=resolved_output.sanitized_plot_timeline,
            reveal_plan=resolved_output.reveal_plan,
            cleaned_text_count=resolved_output.cleaned_text_count,
            sanitizer_gate_passed=resolved_output.sanitizer_gate_passed,
            residual_issues=resolved_output.residual_issues,
            rule_trace=self._build_rule_trace(resolved_output, sanitizer_source),
        )

    def _resolve_output(
        self,
        payload: StorySanitizerInput,
        heuristic_output: StorySanitizerOutput,
    ) -> tuple[StorySanitizerOutput, str]:
        mode = self.settings.story_sanitizer_generation_mode
        if mode == "heuristic":
            return heuristic_output, "heuristic"

        last_error: Exception | None = None
        attempts = max(1, self.settings.story_sanitizer_model_retries + 1)
        for _ in range(attempts):
            try:
                generated_output = self._generate_output_with_model(payload, heuristic_output)
                normalized = self._normalize_model_output(
                    generated_output=generated_output,
                    heuristic_output=heuristic_output,
                )
                return normalized, "model"
            except Exception as exc:
                last_error = exc

        if self.settings.story_sanitizer_model_fallback_to_heuristic:
            error_type = type(last_error).__name__ if last_error else "unknown"
            return heuristic_output, f"heuristic_fallback:{error_type}"
        if last_error is not None:
            raise last_error
        raise RuntimeError("Story sanitizer model mode failed without an explicit error.")

    def _generate_output_with_model(
        self,
        payload: StorySanitizerInput,
        heuristic_output: StorySanitizerOutput,
    ) -> StorySanitizerOutput:
        return self.openai_client.structured_response(
            node_name=self.node_name,
            prompt=self.load_prompt(),
            input_payload=self._build_model_input_payload(payload, heuristic_output),
            response_model=StorySanitizerOutput,
        )

    def _build_model_input_payload(
        self,
        payload: StorySanitizerInput,
        heuristic_output: StorySanitizerOutput,
    ) -> dict:
        return {
            "task": "Only sanitize and compress existing full-text control artifacts. Do not reinterpret the novel.",
            "global_story_control": payload.global_story_control.model_dump(mode="json"),
            "character_bible": payload.character_bible.model_dump(mode="json"),
            "plot_timeline": payload.plot_timeline.model_dump(mode="json"),
            "full_text_readiness_report": payload.full_text_readiness_report.model_dump(mode="json"),
            "reference_heuristic_sanitized_output": heuristic_output.model_dump(mode="json"),
            "output_contract": {
                "must_keep_control_stage": "sanitized",
                "must_preserve_coverage_metadata": True,
                "must_keep_source_refs": True,
                "must_reduce_raw_novel_like_sentences": True,
                "required_non_empty_fields": [
                    "sanitized_story_control",
                    "sanitized_character_bible",
                    "sanitized_plot_timeline",
                    "reveal_plan",
                ],
            },
        }

    def _normalize_model_output(
        self,
        *,
        generated_output: StorySanitizerOutput,
        heuristic_output: StorySanitizerOutput,
    ) -> StorySanitizerOutput:
        heuristic_story = heuristic_output.sanitized_story_control
        generated_story = generated_output.sanitized_story_control
        story_control = GlobalStoryControl(
            novel_id=heuristic_story.novel_id,
            title=heuristic_story.title,
            control_stage="sanitized",
            overview=generated_story.overview or heuristic_story.overview,
            main_conflicts=generated_story.main_conflicts or heuristic_story.main_conflicts,
            must_keep_candidates=generated_story.must_keep_candidates or heuristic_story.must_keep_candidates,
            global_story_map=generated_story.global_story_map or heuristic_story.global_story_map,
            character_bible=generated_story.character_bible or heuristic_story.character_bible,
            secret_reveal_table=generated_story.secret_reveal_table or heuristic_story.secret_reveal_table,
            must_remember_rules=generated_story.must_remember_rules or heuristic_story.must_remember_rules,
            chapter_chunk_ids=heuristic_story.chapter_chunk_ids,
            total_chapters=heuristic_story.total_chapters,
            covered_chapter_count=heuristic_story.covered_chapter_count,
            covered_chapter_range=heuristic_story.covered_chapter_range,
            total_chunks=heuristic_story.total_chunks,
            covered_chunk_count=heuristic_story.covered_chunk_count,
            full_text_coverage_complete=heuristic_story.full_text_coverage_complete,
            global_merge_stable=heuristic_story.global_merge_stable,
            source_refs=heuristic_story.source_refs,
            uncertainty_notes=generated_story.uncertainty_notes or heuristic_story.uncertainty_notes,
        )

        generated_character_bible = generated_output.sanitized_character_bible
        heuristic_character_bible = heuristic_output.sanitized_character_bible
        character_bible = CharacterBibleArtifact(
            novel_id=heuristic_character_bible.novel_id,
            title=heuristic_character_bible.title,
            full_text_coverage_complete=heuristic_character_bible.full_text_coverage_complete,
            global_merge_stable=heuristic_character_bible.global_merge_stable,
            covered_chapter_range=heuristic_character_bible.covered_chapter_range,
            total_characters=len(
                generated_character_bible.characters or heuristic_character_bible.characters
            ),
            characters=generated_character_bible.characters or heuristic_character_bible.characters,
        )

        generated_plot_timeline = generated_output.sanitized_plot_timeline
        heuristic_plot_timeline = heuristic_output.sanitized_plot_timeline
        plot_timeline = PlotTimelineArtifact(
            novel_id=heuristic_plot_timeline.novel_id,
            title=heuristic_plot_timeline.title,
            full_text_coverage_complete=heuristic_plot_timeline.full_text_coverage_complete,
            global_merge_stable=heuristic_plot_timeline.global_merge_stable,
            covered_chapter_range=heuristic_plot_timeline.covered_chapter_range,
            total_events=len(generated_plot_timeline.timeline or heuristic_plot_timeline.timeline),
            timeline=generated_plot_timeline.timeline or heuristic_plot_timeline.timeline,
        )

        generated_reveal_plan = generated_output.reveal_plan
        heuristic_reveal_plan = heuristic_output.reveal_plan
        reveal_plan = RevealPlanArtifact(
            novel_id=heuristic_reveal_plan.novel_id,
            title=heuristic_reveal_plan.title,
            total_reveals=len(generated_reveal_plan.reveals or heuristic_reveal_plan.reveals),
            reveals=generated_reveal_plan.reveals or heuristic_reveal_plan.reveals,
        )

        residual_issues = generated_output.residual_issues or heuristic_output.residual_issues
        cleaned_text_count = max(generated_output.cleaned_text_count, heuristic_output.cleaned_text_count)
        sanitizer_gate_passed = (
            heuristic_output.sanitizer_gate_passed
            and generated_output.sanitizer_gate_passed
            and not residual_issues
        )
        return StorySanitizerOutput(
            sanitized_story_control=story_control,
            sanitized_character_bible=character_bible,
            sanitized_plot_timeline=plot_timeline,
            reveal_plan=reveal_plan,
            cleaned_text_count=cleaned_text_count,
            sanitizer_gate_passed=sanitizer_gate_passed,
            residual_issues=residual_issues,
            rule_trace=[],
        )

    def _build_rule_trace(
        self,
        output: StorySanitizerOutput,
        sanitizer_source: str,
    ) -> list[str]:
        generation_mode = "model" if sanitizer_source == "model" else "heuristic"
        return [
            f"generation_mode={generation_mode}",
            f"sanitizer_source={sanitizer_source}",
            f"cleaned_text_count={output.cleaned_text_count}",
            f"sanitized_story_map_count={len(output.sanitized_story_control.global_story_map)}",
            f"sanitized_character_count={output.sanitized_character_bible.total_characters}",
            f"sanitized_timeline_event_count={output.sanitized_plot_timeline.total_events}",
            f"reveal_plan_count={output.reveal_plan.total_reveals}",
            f"sanitizer_gate_passed={output.sanitizer_gate_passed}",
        ]
