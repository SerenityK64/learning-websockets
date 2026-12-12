from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass, replace
from typing import Any

from .config import DeviceConfig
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


@dataclass(frozen=True)
class DeviceStatus:
    device_id: str
    assigned_source: int
    connected: bool = False
    last_heartbeat: float | None = None
    connected_at: float | None = None
    connection_id: str | None = None
    remote_address: str | None = None


class DeviceRegistry:
    def __init__(self, devices: tuple[DeviceConfig, ...]) -> None:
        self._lock = threading.RLock()
        self._devices = {
            device.device_id: DeviceStatus(
                device_id=device.device_id,
                assigned_source=device.source,
            )
            for device in devices
        }

    def connect(
        self,
        device_id: str,
        connection_id: str,
        remote_address: str | None,
        *,
        now: float | None = None,
        connected_at: float | None = None,
    ) -> bool:
        with self._lock:
            current = self._devices.get(device_id)
            if current is None:
                return False
            heartbeat_time = time.monotonic() if now is None else now
            connection_time = time.time() if connected_at is None else connected_at
            self._devices[device_id] = replace(
                current,
                connected=True,
                last_heartbeat=heartbeat_time,
                connected_at=connection_time,
                connection_id=connection_id,
                remote_address=remote_address,
            )
            return True

    def heartbeat(
        self,
        device_id: str,
        connection_id: str,
        *,
        now: float | None = None,
    ) -> bool:
        with self._lock:
            current = self._devices.get(device_id)
            if (
                current is None
                or not current.connected
                or current.connection_id != connection_id
            ):
                return False
            self._devices[device_id] = replace(
                current,
                last_heartbeat=time.monotonic() if now is None else now,
            )
            return True

    def disconnect(self, device_id: str, connection_id: str) -> bool:
        with self._lock:
            current = self._devices.get(device_id)
            if (
                current is None
                or current.connection_id != connection_id
            ):
                return False
            self._devices[device_id] = replace(
                current,
                connected=False,
                connection_id=None,
                remote_address=None,
            )
            return True

    def is_current(self, device_id: str, connection_id: str) -> bool:
        with self._lock:
            current = self._devices.get(device_id)
            return bool(
                current
                and current.connected
                and current.connection_id == connection_id
            )

    def snapshot(self, device_id: str) -> DeviceStatus | None:
        with self._lock:
            current = self._devices.get(device_id)
            return replace(current) if current is not None else None

    def snapshots(self) -> tuple[DeviceStatus, ...]:
        with self._lock:
            return tuple(replace(status) for status in self._devices.values())