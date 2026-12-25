from __future__ import annotations

import asyncio
import secrets
import time
from io import BytesIO
from typing import Any

import qrcode
from qrcode.image.svg import SvgPathImage

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError

from .config import DeviceConfig, FRONTEND_DIR, Settings
from .logging_config import logger
from .models import (
    DeviceHeartbeat,
    DeviceHeartbeatAck,
    DeviceMonitorResponse,
    DeviceStatusResponse,
    DeviceTallyMessage,
    MonitorState,
    NetworkStatus,
    OperatorHeartbeat,
    OperatorSessionResponse,
    PairingStatusResponse,
)
from .services.network import network_status
from .state import DeviceRegistry, MonitorStateStore, PairingStore


class PairingRequest(BaseModel):
    source: int = Field(ge=1)
    operator_name: str = Field(min_length=1, max_length=60)


OPERATOR_HEARTBEAT_TIMEOUT_SECONDS = 15.0


def _pairing_qr_payload(
    request: Request,
    settings: Settings,
    source: int,
    camera_label: str,
    operator_name: str,
    token: str,
) -> dict[str, Any]:
    base_url = settings.public_base_url or network_status(
        "",
        str(request.base_url),
    ).app_url
    pair_url = base_url + f"/pair/{token}"
    qr = qrcode.make(pair_url, image_factory=SvgPathImage)
    output = BytesIO()
    qr.save(output)
    return {
        "source": source,
        "camera_label": camera_label,
        "operator_name": operator_name,
        "pair_url": pair_url,
        "qr_svg": output.getvalue().decode("utf-8"),
    }


def _bearer_token(websocket: WebSocket) -> str | None:
    authorization = websocket.headers.get("authorization")
    if authorization is None:
        return None
    scheme, separator, token = authorization.partition(" ")
    if separator != " " or scheme.lower() != "bearer" or not token:
        return None
    return token


def _device_tally_values(
    snapshot: MonitorState,
    device: DeviceConfig,
    camera_label: str,
) -> dict[str, Any]:
    camera = next(
        (
            camera
            for camera in snapshot.cameras
            if camera.source == device.source
        ),
        None,
    )
    tally_valid = snapshot.tally_valid and camera is not None
    program = bool(
        snapshot.connected
        and tally_valid
        and camera is not None
        and camera.on_air
    )
    preview = bool(
        snapshot.connected
        and tally_valid
        and camera is not None
        and camera.preview
    )
    if not snapshot.connected or not tally_valid:
        state = "disconnected"
    elif program and preview:
        state = "both"
    elif program:
        state = "program"
    elif preview:
        state = "preview"
    else:
        state = "off"
    return {
        "device_id": device.device_id,
        "source": device.source,
        "camera_label": camera_label,
        "atem_connected": snapshot.connected,
        "tally_valid": tally_valid,
        "program": program,
        "preview": preview,
        "state": state,
    }


def register_routes(
    app: FastAPI,
    state: MonitorStateStore,
    settings: Settings,
    pairings: PairingStore,
    devices: DeviceRegistry,
) -> None:

    @app.get("/")
    async def dashboard():
        return FileResponse(FRONTEND_DIR / "index.html")

    @app.get("/producer")
    async def producer_dashboard():
        return FileResponse(FRONTEND_DIR / "producer.html")

    @app.get("/devices")
    async def device_monitor():
        return FileResponse(FRONTEND_DIR / "devices.html")

    @app.get("/pair/{token}")
    async def pairing_page(token: str):
        if pairings.find(token) is None:
            raise HTTPException(status_code=404, detail="This pairing is no longer active.")
        return FileResponse(FRONTEND_DIR / "camera.html")

    @app.get("/api/status", response_model=MonitorState)
    async def get_status():
        return state.snapshot()

    @app.get("/api/network", response_model=NetworkStatus)
    def get_network_status(request: Request):
        return network_status(settings.public_base_url, str(request.base_url))

    @app.post("/api/pairings")
    async def create_pairing(request: Request, pairing: PairingRequest):
        camera_config = settings.camera(pairing.source)
        if camera_config is None:
            raise HTTPException(status_code=400, detail="Unknown camera source.")
        operator_name = pairing.operator_name.strip()
        if not operator_name:
            raise HTTPException(status_code=400, detail="Operator name is required.")

        created = pairings.create(pairing.source, operator_name)
        return _pairing_qr_payload(
            request,
            settings,
            pairing.source,
            camera_config.label,
            operator_name,
            created.token,
        )

    @app.get("/api/pairings", response_model=list[PairingStatusResponse])
    async def get_pairings():
        now = time.monotonic()
        return [
            PairingStatusResponse(
                source=pairing.source,
                camera_label=(
                    camera.label
                    if (camera := settings.camera(pairing.source))
                    else f"Source {pairing.source}"
                ),
                operator_name=pairing.operator_name,
                token_hint=f"…{pairing.token[-6:]}",
                created_at=pairing.created_at,
                sessions=[
                    OperatorSessionResponse(
                        connection_id=session.connection_id,
                        remote_address=session.remote_address,
                        connected_at=session.connected_at,
                        heartbeat_age_seconds=max(
                            0.0,
                            now - session.last_heartbeat,
                        ),
                        connected=session.connected,
                        disconnected_at=session.disconnected_at,
                    )
                    for session in pairings.sessions(pairing.source)
                ],
            )
            for pairing in pairings.pairings()
        ]

    @app.get("/api/pairings/{source}")
    async def get_pairing(request: Request, source: int):
        pairing = pairings.get(source)
        camera_config = settings.camera(source)
        if pairing is None or camera_config is None:
            raise HTTPException(status_code=404, detail="No active pairing.")
        return _pairing_qr_payload(
            request,
            settings,
            source,
            camera_config.label,
            pairing.operator_name,
            pairing.token,
        )

    @app.get("/api/cameras")
    async def get_cameras():
        return [
            {"source": camera.source, "label": camera.label}
            for camera in settings.cameras
        ]

    @app.get("/api/devices", response_model=DeviceMonitorResponse)
    async def get_devices():
        now = time.monotonic()
        return DeviceMonitorResponse(
            heartbeat_interval_seconds=settings.heartbeat_interval,
            timeout_seconds=settings.device_timeout,
            devices=[
                DeviceStatusResponse(
                    device_id=device.device_id,
                    source=device.assigned_source,
                    camera_label=(
                        camera.label
                        if (camera := settings.camera(device.assigned_source))
                        else f"Source {device.assigned_source}"
                    ),
                    connected=device.connected,
                    heartbeat_age_seconds=(
                        max(0.0, now - device.last_heartbeat)
                        if device.last_heartbeat is not None
                        else None
                    ),
                    connected_at=device.connected_at,
                    remote_address=device.remote_address,
                )
                for device in devices.snapshots()
            ],
        )

    @app.websocket("/ws")
    async def websocket_status(websocket: WebSocket):
        await websocket.accept()
        logger.info("Producer WebSocket connected: %s", websocket.client)
        try:
            while True:
                await websocket.send_json(state.snapshot().model_dump(mode="json"))
                await asyncio.sleep(0.25)
        except WebSocketDisconnect:
            logger.info("Producer WebSocket disconnected: %s", websocket.client)
        except Exception:
            logger.exception("Producer WebSocket failed: %s", websocket.client)

    @app.websocket("/ws/camera/{token}")
    async def websocket_camera(websocket: WebSocket, token: str):
        pairing = pairings.find(token)
        if pairing is None:
            await websocket.close(code=1008, reason="Pairing is no longer active")
            return

        source = pairing.source
        operator_name = pairing.operator_name
        camera_config = settings.camera(source)
        if camera_config is None:
            await websocket.close(code=1008, reason="Camera source is no longer configured")
            return
        connection_id = secrets.token_urlsafe(12)
        remote_address = (
            f"{websocket.client.host}:{websocket.client.port}"
            if websocket.client is not None
            else None
        )
        await websocket.accept()
        if pairings.connect(token, connection_id, remote_address) is None:
            await websocket.close(code=1008, reason="Pairing is no longer active")
            return
        logger.info(
            "Camera WebSocket connected: source=%s connection_id=%s client=%s",
            source,
            connection_id,
            websocket.client,
        )
        receive_task: asyncio.Task[Any] | None = None
        try:
            last_heartbeat_sequence = 0
            receive_task = asyncio.create_task(websocket.receive_json())
            while True:
                current = pairings.find(token)
                if current is None or current.source != source:
                    await websocket.send_json({"event": "pairing_replaced"})
                    await websocket.close(code=1008, reason="Pairing was replaced")
                    return

                session = pairings.session(connection_id)
                if session is None:
                    await websocket.close(code=1011, reason="Session tracking failed")
                    return
                heartbeat_remaining = (
                    OPERATOR_HEARTBEAT_TIMEOUT_SECONDS
                    - (time.monotonic() - session.last_heartbeat)
                )
                if heartbeat_remaining <= 0:
                    await websocket.close(
                        code=4001,
                        reason="Browser heartbeat timeout",
                    )
                    return

                done, _ = await asyncio.wait(
                    {receive_task},
                    timeout=min(0.25, heartbeat_remaining),
                )
                if receive_task in done:
                    try:
                        heartbeat = OperatorHeartbeat.model_validate(
                            receive_task.result()
                        )
                    except ValidationError:
                        await websocket.close(
                            code=1002,
                            reason="Invalid heartbeat message",
                        )
                        return
                    if heartbeat.sequence <= last_heartbeat_sequence:
                        await websocket.close(
                            code=1002,
                            reason="Invalid heartbeat sequence",
                        )
                        return
                    if not pairings.heartbeat(connection_id):
                        await websocket.close(
                            code=1008,
                            reason="Pairing was replaced",
                        )
                        return
                    last_heartbeat_sequence = heartbeat.sequence
                    await websocket.send_json({
                        "event": "heartbeat_ack",
                        "sequence": heartbeat.sequence,
                    })
                    receive_task = asyncio.create_task(websocket.receive_json())

                snapshot = state.snapshot()
                camera = next(
                    (camera for camera in snapshot.cameras if camera.source == source),
                    None,
                )
                await websocket.send_json({
                    "operator_name": operator_name,
                    "camera_label": camera_config.label,
                    "connected": snapshot.connected,
                    "status": (
                        "program" if camera and camera.on_air
                        else "preview" if camera and camera.preview
                        else "standby"
                    ),
                    "message": snapshot.message,
                })
        except WebSocketDisconnect:
            logger.info(
                "Camera WebSocket disconnected: source=%s client=%s",
                source,
                websocket.client,
            )
        except Exception:
            logger.exception(
                "Camera WebSocket failed: source=%s client=%s",
                source,
                websocket.client,
            )
        finally:
            if receive_task is not None and not receive_task.done():
                receive_task.cancel()
                await asyncio.gather(receive_task, return_exceptions=True)
            pairings.disconnect(connection_id)

    @app.websocket("/ws/device/{device_id}")
    async def websocket_device(websocket: WebSocket, device_id: str):
        device = settings.device(device_id)
        provided_token = _bearer_token(websocket)
        if (
            device is None
            or provided_token is None
            or not secrets.compare_digest(provided_token, device.token)
        ):
            logger.warning(
                "Rejected device WebSocket authentication: device_id=%s client=%s",
                device_id,
                websocket.client,
            )
            await websocket.close(code=1008, reason="Authentication failed")
            return

        camera_config = settings.camera(device.source)
        if camera_config is None:
            logger.error(
                "Device camera source is not configured: device_id=%s source=%s",
                device_id,
                device.source,
            )
            await websocket.close(code=1011, reason="Device configuration error")
            return

        connection_id = secrets.token_urlsafe(18)
        remote_address = (
            f"{websocket.client.host}:{websocket.client.port}"
            if websocket.client is not None
            else None
        )
        await websocket.accept()
        if not devices.connect(
            device_id,
            connection_id,
            remote_address,
        ):
            await websocket.close(code=1011, reason="Device registry error")
            return

        logger.info(
            "Device WebSocket connected: device_id=%s source=%s client=%s",
            device_id,
            device.source,
            websocket.client,
        )
        receive_task: asyncio.Task[Any] | None = None
        try:
            tally_sequence = 1
            last_heartbeat_sequence = 0
            last_tally = _device_tally_values(
                state.snapshot(),
                device,
                camera_config.label,
            )
            await websocket.send_json(
                DeviceTallyMessage(
                    sequence=tally_sequence,
                    **last_tally,
                ).model_dump(mode="json")
            )
            receive_task = asyncio.create_task(websocket.receive_json())

            while True:
                if not devices.is_current(device_id, connection_id):
                    await websocket.close(
                        code=4002,
                        reason="Connection replaced",
                    )
                    return

                device_status = devices.snapshot(device_id)
                if (
                    device_status is None
                    or device_status.last_heartbeat is None
                ):
                    await websocket.close(
                        code=1011,
                        reason="Device registry error",
                    )
                    return

                heartbeat_remaining = (
                    settings.device_timeout
                    - (time.monotonic() - device_status.last_heartbeat)
                )
                if heartbeat_remaining <= 0:
                    logger.warning(
                        "Device heartbeat timed out: device_id=%s",
                        device_id,
                    )
                    await websocket.close(
                        code=4001,
                        reason="Heartbeat timeout",
                    )
                    return

                done, _ = await asyncio.wait(
                    {receive_task},
                    timeout=min(0.25, heartbeat_remaining),
                )
                if receive_task in done:
                    try:
                        heartbeat = DeviceHeartbeat.model_validate(
                            receive_task.result()
                        )
                    except ValidationError:
                        logger.warning(
                            "Device sent an invalid message: device_id=%s",
                            device_id,
                        )
                        await websocket.close(
                            code=1002,
                            reason="Invalid heartbeat message",
                        )
                        return
                    if heartbeat.sequence <= last_heartbeat_sequence:
                        logger.warning(
                            "Device sent a non-increasing heartbeat sequence: "
                            "device_id=%s",
                            device_id,
                        )
                        await websocket.close(
                            code=1002,
                            reason="Invalid heartbeat sequence",
                        )
                        return
                    if not devices.heartbeat(device_id, connection_id):
                        await websocket.close(
                            code=4002,
                            reason="Connection replaced",
                        )
                        return
                    last_heartbeat_sequence = heartbeat.sequence
                    await websocket.send_json(
                        DeviceHeartbeatAck(
                            sequence=heartbeat.sequence,
                        ).model_dump(mode="json")
                    )
                    receive_task = asyncio.create_task(websocket.receive_json())

                current_tally = _device_tally_values(
                    state.snapshot(),
                    device,
                    camera_config.label,
                )
                if current_tally != last_tally:
                    tally_sequence += 1
                    await websocket.send_json(
                        DeviceTallyMessage(
                            sequence=tally_sequence,
                            **current_tally,
                        ).model_dump(mode="json")
                    )
                    last_tally = current_tally
        except WebSocketDisconnect:
            logger.info(
                "Device WebSocket disconnected: device_id=%s source=%s client=%s",
                device_id,
                device.source,
                websocket.client,
            )
        except Exception:
            logger.exception(
                "Device WebSocket failed: device_id=%s source=%s client=%s",
                device_id,
                device.source,
                websocket.client,
            )
            try:
                await websocket.close(code=1011, reason="Device connection failed")
            except RuntimeError:
                logger.debug(
                    "Device WebSocket was already closed: device_id=%s",
                    device_id,
                )
        finally:
            if receive_task is not None and not receive_task.done():
                receive_task.cancel()
                await asyncio.gather(receive_task, return_exceptions=True)
            devices.disconnect(device_id, connection_id)
