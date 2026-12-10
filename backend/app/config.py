from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR.parent / "frontend"
LOG_DIR = BASE_DIR / "logs"

load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    atem_ip: str
    public_base_url: str
    camera_count: int
    camera_labels: tuple[str, ...]
    log_level: str


def load_settings() -> Settings:
    camera_count = int(os.getenv("CAMERA_COUNT", "5"))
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

    return Settings(
        atem_ip=os.getenv("ATEM_IP", "").strip(),
        public_base_url=os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/"),
        camera_count=camera_count,
        camera_labels=tuple(labels[:camera_count]),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
    )