from __future__ import annotations

from schemas.qa import QAGrowthOutput
from schemas.script import ScriptWriterOutput
from schemas.season import EpisodePlannerOutput


def has_full_episode_plan(output: EpisodePlannerOutput, expected_total: int | None = None) -> bool:
    target_total = expected_total if expected_total is not None else output.season_plan.total_episodes
    return len(output.episode_cards) == target_total


def has_full_script_batch(output: ScriptWriterOutput, expected_total: int = 10) -> bool:
    return len(output.episode_scripts) == expected_total


def cliffhanger_uniqueness_ratio(output: EpisodePlannerOutput) -> float:
    cliffhangers = [card.cliffhanger for card in output.episode_cards]
    if not cliffhangers:
        return 0.0
    return len(set(cliffhangers)) / len(cliffhangers)


def average_dialogue_length(output: ScriptWriterOutput) -> float:
    lines = [
        len(dialogue.text)
        for script in output.episode_scripts
        for scene in script.scenes
        for dialogue in scene.dialogue
    ]
    return sum(lines) / len(lines) if lines else 0.0


def exit_hook_rate(output: ScriptWriterOutput) -> float:
    scenes = [scene for script in output.episode_scripts for scene in script.scenes]
    if not scenes:
        return 0.0
    hooked = [scene for scene in scenes if scene.exit_hook]
    return len(hooked) / len(scenes)


def has_enough_growth_titles(output: QAGrowthOutput, minimum: int = 30) -> bool:
    return len(output.growth_package.cover_titles) >= minimum
