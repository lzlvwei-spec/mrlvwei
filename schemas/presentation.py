from __future__ import annotations

from pydantic import Field

from schemas.common import StrictBaseModel


class ReadableField(StrictBaseModel):
    label: str
    value: str


class DownloadOption(StrictBaseModel):
    label: str
    format: str
    filename: str
    url: str


class ReadableArtifactEnvelope(StrictBaseModel):
    run_id: str
    artifact_name: str
    display_title: str
    summary_fields: list[ReadableField] = Field(default_factory=list)
    readable_html: str
    available_downloads: list[DownloadOption] = Field(default_factory=list)
