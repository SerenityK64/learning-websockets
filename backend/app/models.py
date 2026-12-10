from __future__ import annotations

from pydantic import BaseModel, Field


class CameraStatus(BaseModel):
    source: int = Field(ge=1)
    label: str
    on_air: bool
    preview: bool


class MonitorState(BaseModel):
    connected: bool = False
    switcher_ip: str | None = None
    program_source: int | None = None
    preview_source: int | None = None
    program_label: str | None = None
    preview_label: str | None = None
    cameras: list[CameraStatus] = Field(default_factory=list)
    message: str