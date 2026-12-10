from __future__ import annotations

from pydantic import BaseModel, Field


class CameraStatus(BaseModel):
    source: int = Field(ge=1)
    label: str
    on_air: bool
    preview: bool


class MonitorState(BaseModel):
    connected: bool = False
    tally_valid: bool = False
    switcher_ip: str | None = None
    program_source: int | None = None
    preview_source: int | None = None
    program_label: str | None = None
    preview_label: str | None = None
    cameras: list[CameraStatus] = Field(default_factory=list)
    message: str


class NetworkStatus(BaseModel):
    wifi_ssid: str | None = None
    wifi_signal_percent: int | None = Field(default=None, ge=0, le=100)
    wifi_interface: str | None = None
    app_url: str
    app_ip: str | None = None