from __future__ import annotations

import threading
import secrets
from typing import Any

from .models import MonitorState


class MonitorStateStore:
    def __init__(self, switcher_ip: str | None) -> None:
        self._lock = threading.RLock()
        self._data = MonitorState(
            connected=False,
            switcher_ip=switcher_ip,
            message="Set ATEM_IP in backend/.env, then restart the server.",
        )

    def update(self, values: dict[str, Any]) -> None:
        with self._lock:
            self._data = MonitorState.model_validate({
                **self._data.model_dump(),
                **values,
            })

    def snapshot(self) -> MonitorState:
        with self._lock:
            return self._data.model_copy(deep=True)


class PairingStore:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._pairings: dict[int, tuple[str, str]] = {}

    def create(self, source: int, operator_name: str) -> str:
        token = secrets.token_urlsafe(18)
        with self._lock:
            self._pairings[source] = (token, operator_name)
        return token

    def get(self, source: int) -> tuple[str, str] | None:
        with self._lock:
            return self._pairings.get(source)

    def find(self, token: str) -> tuple[int, str] | None:
        with self._lock:
            for source, pairing in self._pairings.items():
                if pairing[0] == token:
                    return source, pairing[1]
        return None