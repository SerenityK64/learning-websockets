from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR.parent / "frontend"
LOG_DIR = BASE_DIR / "logs"

load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class CameraConfig:
    source: int
    label: str


@dataclass(frozen=True)
class DeviceConfig:
    device_id: str
    token: str = field(repr=False)
    source: int


@dataclass(frozen=True)
class Settings:
    atem_ip: str
    public_base_url: str
    cameras: tuple[CameraConfig, ...]
    log_level: str
    devices: tuple[DeviceConfig, ...] = ()
    heartbeat_interval: float = 5.0
    device_timeout: float = 15.0

    @property
    def camera_count(self) -> int:
        return len(self.cameras)

    @property
    def camera_labels(self) -> tuple[str, ...]:
        return tuple(camera.label for camera in self.cameras)

    def camera(self, source: int) -> CameraConfig | None:
        return next(
            (camera for camera in self.cameras if camera.source == source),
            None,
        )

    def device(self, device_id: str) -> DeviceConfig | None:
        return next(
            (device for device in self.devices if device.device_id == device_id),
            None,
        )


def _explicit_cameras(value: str) -> tuple[CameraConfig, ...]:
    try:
        raw_cameras: Any = json.loads(value)
    except json.JSONDecodeError as error:
        raise ValueError("CAMERAS_JSON must be valid JSON.") from error
    if not isinstance(raw_cameras, list) or not raw_cameras:
        raise ValueError("CAMERAS_JSON must be a non-empty JSON array.")

    cameras: list[CameraConfig] = []
    sources: set[int] = set()
    for item in raw_cameras:
        if not isinstance(item, dict):
            raise ValueError("Each CAMERAS_JSON entry must be an object.")
        source = item.get("source")
        label = item.get("label")
        if not isinstance(source, int) or isinstance(source, bool) or source < 1:
            raise ValueError("Each camera source must be a positive integer.")
        if source in sources:
            raise ValueError(f"Duplicate camera source in CAMERAS_JSON: {source}.")
        if not isinstance(label, str) or not label.strip():
            raise ValueError(f"Camera source {source} must have a label.")
        sources.add(source)
        cameras.append(CameraConfig(source=source, label=label.strip()))
    return tuple(cameras)


def _legacy_cameras() -> tuple[CameraConfig, ...]:
    camera_count = int(os.getenv("CAMERA_COUNT", "5"))
    if camera_count < 1:
        raise ValueError("CAMERA_COUNT must be at least 1.")
    labels = [
        value.strip()
        for value in os.getenv("CAMERA_LABELS", "").split(",")
        if value.strip()
    ]
    if len(labels) < camera_count:
        labels.extend(
            f"Camera {index}"
            for index in range(len(labels) + 1, camera_count + 1)
        )
    return tuple(
        CameraConfig(source=source, label=labels[source - 1])
        for source in range(1, camera_count + 1)
    )


def _devices(
    value: str,
    cameras: tuple[CameraConfig, ...],
) -> tuple[DeviceConfig, ...]:
    if not value:
        return ()
    try:
        raw_devices: Any = json.loads(value)
    except json.JSONDecodeError as error:
        raise ValueError("ESP32_DEVICES_JSON must be valid JSON.") from error
    if not isinstance(raw_devices, list):
        raise ValueError("ESP32_DEVICES_JSON must be a JSON array.")

    camera_sources = {camera.source for camera in cameras}
    device_ids: set[str] = set()
    tokens: set[str] = set()
    devices: list[DeviceConfig] = []
    for item in raw_devices:
        if not isinstance(item, dict):
            raise ValueError("Each ESP32_DEVICES_JSON entry must be an object.")
        device_id = item.get("device_id")
        token = item.get("token")
        source = item.get("source")
        if not isinstance(device_id, str) or not device_id.strip():
            raise ValueError("Each ESP32 device must have a non-empty device_id.")
        device_id = device_id.strip()
        if device_id in device_ids:
            raise ValueError("ESP32 device IDs must be unique.")
        if not isinstance(token, str) or not token.strip():
            raise ValueError("Each ESP32 device must have a non-empty token.")
        if token in tokens:
            raise ValueError("ESP32 device tokens must be unique.")
        if (
            not isinstance(source, int)
            or isinstance(source, bool)
            or source not in camera_sources
        ):
            raise ValueError(
                f"ESP32 device {device_id} must use a configured camera source."
            )
        device_ids.add(device_id)
        tokens.add(token)
        devices.append(DeviceConfig(
            device_id=device_id,
            token=token,
            source=source,
        ))
    return tuple(devices)


def _positive_float(name: str, default: str) -> float:
    try:
        value = float(os.getenv(name, default))
    except ValueError as error:
        raise ValueError(f"{name} must be a number.") from error
    if value <= 0:
        raise ValueError(f"{name} must be greater than zero.")
    return value


def load_settings() -> Settings:
    cameras_json = os.getenv("CAMERAS_JSON", "").strip()
    cameras = _explicit_cameras(cameras_json) if cameras_json else _legacy_cameras()
    heartbeat_interval = _positive_float(
        "ESP32_HEARTBEAT_INTERVAL_SECONDS",
        "5",
    )
    device_timeout = _positive_float("ESP32_DEVICE_TIMEOUT_SECONDS", "15")
    if device_timeout <= heartbeat_interval * 2:
        raise ValueError(
            "ESP32_DEVICE_TIMEOUT_SECONDS must be greater than twice "
            "ESP32_HEARTBEAT_INTERVAL_SECONDS."
        )
    return Settings(
        atem_ip=os.getenv("ATEM_IP", "").strip(),
        public_base_url=os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/"),
        cameras=cameras,
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
        devices=_devices(
            os.getenv("ESP32_DEVICES_JSON", "").strip(),
            cameras,
        ),
        heartbeat_interval=heartbeat_interval,
        device_timeout=device_timeout,
    )