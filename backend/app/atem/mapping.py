from __future__ import annotations

from typing import Any

from ..config import Settings
from ..models import CameraStatus


def source_label(source: Any, settings: Settings) -> str:
    try:
        source_number = int(source)
    except (TypeError, ValueError):
        return f"Source {source}"
    camera = settings.camera(source_number)
    if camera is not None:
        return camera.label
    return f"Source {source_number}"


def camera_status(
    program_source: int | None,
    preview_source: int | None,
    settings: Settings,
) -> list[CameraStatus]:
    return [
        CameraStatus(
            source=camera.source,
            label=camera.label,
            on_air=program_source == camera.source,
            preview=preview_source == camera.source,
        )
        for camera in settings.cameras
    ]