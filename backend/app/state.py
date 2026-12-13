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


@dataclass(frozen=True)
class Pairing:
    source: int
    token: str
    operator_name: str
    created_at: float


@dataclass(frozen=True)
class OperatorSession:
    connection_id: str
    token: str
    source: int
    connected: bool
    connected_at: float
    last_heartbeat: float
    remote_address: str | None
    disconnected_at: float | None = None


class PairingStore:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._pairings: dict[int, Pairing] = {}
        self._sessions: dict[str, OperatorSession] = {}

    def create(
        self,
        source: int,
        operator_name: str,
        *,
        created_at: float | None = None,
    ) -> Pairing:
        pairing = Pairing(
            source=source,
            token=secrets.token_urlsafe(18),
            operator_name=operator_name,
            created_at=time.time() if created_at is None else created_at,
        )
        with self._lock:
            self._pairings[source] = pairing
            self._sessions = {
                connection_id: session
                for connection_id, session in self._sessions.items()
                if session.source != source
            }
        return pairing

    def get(self, source: int) -> Pairing | None:
        with self._lock:
            return self._pairings.get(source)

    def find(self, token: str) -> Pairing | None:
        with self._lock:
            for pairing in self._pairings.values():
                if secrets.compare_digest(pairing.token, token):
                    return pairing
        return None

    def pairings(self) -> tuple[Pairing, ...]:
        with self._lock:
            return tuple(self._pairings.values())

    def connect(
        self,
        token: str,
        connection_id: str,
        remote_address: str | None,
        *,
        now: float | None = None,
        connected_at: float | None = None,
    ) -> OperatorSession | None:
        with self._lock:
            pairing = self.find(token)
            if pairing is None:
                return None
            session = OperatorSession(
                connection_id=connection_id,
                token=token,
                source=pairing.source,
                connected=True,
                connected_at=(
                    time.time() if connected_at is None else connected_at
                ),
                last_heartbeat=time.monotonic() if now is None else now,
                remote_address=remote_address,
            )
            self._sessions[connection_id] = session
            return session

    def heartbeat(
        self,
        connection_id: str,
        *,
        now: float | None = None,
    ) -> bool:
        with self._lock:
            session = self._sessions.get(connection_id)
            if session is None or not session.connected:
                return False
            if self.find(session.token) is None:
                return False
            self._sessions[connection_id] = replace(
                session,
                last_heartbeat=time.monotonic() if now is None else now,
            )
            return True

    def disconnect(
        self,
        connection_id: str,
        *,
        disconnected_at: float | None = None,
    ) -> bool:
        with self._lock:
            session = self._sessions.get(connection_id)
            if session is None or not session.connected:
                return False
            self._sessions[connection_id] = replace(
                session,
                connected=False,
                disconnected_at=(
                    time.time() if disconnected_at is None else disconnected_at
                ),
            )
            return True

    def session(self, connection_id: str) -> OperatorSession | None:
        with self._lock:
            session = self._sessions.get(connection_id)
            return replace(session) if session is not None else None

    def sessions(self, source: int) -> tuple[OperatorSession, ...]:
        with self._lock:
            return tuple(
                replace(session)
                for session in self._sessions.values()
                if session.source == source
            )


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