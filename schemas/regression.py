from __future__ import annotations

from datetime import datetime

from pydantic import Field

from schemas.common import StrictBaseModel


class RegressionSampleResult(StrictBaseModel):
    sample_name: str
    sample_path: str
    sample_group: str
    run_id: str | None = None
    run_status: str = "pending"
    requested_target_length: str = "auto"
    actual_target_length: int = Field(default=0, ge=0)
    recommended_episode_count: int | None = Field(default=None, ge=1)
    chosen_subgenre: str | None = None
    chosen_subgenre_source: str | None = None
    resolved_business_rules_generated: bool = False
    commercial_adapter_generated: bool = False
    episode_cards_generated: bool = False
    episode_card_count: int = Field(default=0, ge=0)
    scripts_generated: bool = False
    script_episode_count: int = Field(default=0, ge=0)
    qa_growth_generated: bool = False
    basic_checks_passed: bool = False
    error_message: str | None = None


class RegressionReport(StrictBaseModel):
    generated_at: datetime
    requested_target_length: str
    sample_count: int = Field(ge=0)
    passed_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    report_path: str
    samples: list[RegressionSampleResult] = Field(default_factory=list)
