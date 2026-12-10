from __future__ import annotations

from typing import Any

from ..config import Settings
from ..models import CameraStatus


def source_label(source: Any, settings: Settings) -> str:
    try:
        source_number = int(source)
    except (TypeError, ValueError):
        return f"Source {source}"
    if 1 <= source_number <= settings.camera_count:
        return settings.camera_labels[source_number - 1]
    return f"Source {source_number}"


def camera_status(
    program_source: int,
    preview_source: int,
    settings: Settings,
) -> list[CameraStatus]:
    return [
        CameraStatus(
            source=source,
            label=settings.camera_labels[source - 1],
            on_air=program_source == source,
            preview=preview_source == source,
        )
        for source in range(1, settings.camera_count + 1)
    ]