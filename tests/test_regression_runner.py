from __future__ import annotations

from pathlib import Path

from config import get_settings
from workflows.run_regression import discover_sample_files, run_regression


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_discover_sample_files_includes_reserved_categories():
    settings = get_settings()
    sample_files = discover_sample_files(settings=settings)
    sample_names = {path.name for path in sample_files}

    assert "urban_sweet_sample.txt" in sample_names
    assert "family_ethics_sample.txt" in sample_names
    assert "urban_reverse_sample.txt" in sample_names


def test_run_regression_generates_report(temp_env):
    sample_path = PROJECT_ROOT / "data" / "samples" / "family_ethics" / "family_ethics_sample.txt"

    report = run_regression(sample_inputs=[str(sample_path)])
    result = report.samples[0]

    assert report.sample_count == 1
    assert report.passed_count == 1
    assert report.requested_target_length == "auto"
    assert Path(report.report_path).exists()
    assert result.run_id
    assert result.run_status == "completed"
    assert result.requested_target_length == "auto"
    assert result.recommended_episode_count in {40, 60, 80, 100}
    assert result.actual_target_length == result.recommended_episode_count
    assert result.chosen_subgenre == "family_ethics"
    assert result.resolved_business_rules_generated
    assert result.commercial_adapter_generated
    assert result.episode_cards_generated
    assert result.episode_card_count == result.actual_target_length
    assert result.scripts_generated
    assert result.script_episode_count == 10
    assert result.qa_growth_generated
    assert result.basic_checks_passed
