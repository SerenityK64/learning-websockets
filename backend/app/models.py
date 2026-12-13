from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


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


class DeviceStatusResponse(BaseModel):
    device_id: str
    source: int = Field(ge=1)
    camera_label: str
    connected: bool
    heartbeat_age_seconds: float | None = Field(default=None, ge=0)
    connected_at: float | None = None
    remote_address: str | None = None


class DeviceMonitorResponse(BaseModel):
    heartbeat_interval_seconds: float = Field(gt=0)
    timeout_seconds: float = Field(gt=0)
    devices: list[DeviceStatusResponse]


class OperatorHeartbeat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["heartbeat"]
    sequence: int = Field(ge=1)


class OperatorSessionResponse(BaseModel):
    connection_id: str
    remote_address: str | None = None
    connected_at: float
    heartbeat_age_seconds: float = Field(ge=0)
    connected: bool
    disconnected_at: float | None = None


class PairingStatusResponse(BaseModel):
    source: int = Field(ge=1)
    camera_label: str
    operator_name: str
    token_hint: str
    created_at: float
    sessions: list[OperatorSessionResponse]


TallyState = Literal["disconnected", "both", "program", "preview", "off"]


class DeviceTallyMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["tally"] = "tally"
    version: Literal[1] = 1
    sequence: int = Field(ge=1)
    device_id: str
    source: int = Field(ge=1)
    camera_label: str
    atem_connected: bool
    tally_valid: bool
    program: bool
    preview: bool
    state: TallyState


class DeviceHeartbeat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["heartbeat"]
    version: Literal[1]
    sequence: int = Field(ge=1)
    uptime_ms: int = Field(ge=0)


class DeviceHeartbeatAck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["heartbeat_ack"] = "heartbeat_ack"
    version: Literal[1] = 1
    sequence: int = Field(ge=1)