from __future__ import annotations

import json
import os
from dataclasses import dataclass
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
class Settings:
    atem_ip: str
    public_base_url: str
    cameras: tuple[CameraConfig, ...]
    log_level: str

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


def load_settings() -> Settings:
    cameras_json = os.getenv("CAMERAS_JSON", "").strip()
    return Settings(
        atem_ip=os.getenv("ATEM_IP", "").strip(),
        public_base_url=os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/"),
        cameras=_explicit_cameras(cameras_json) if cameras_json else _legacy_cameras(),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
    )