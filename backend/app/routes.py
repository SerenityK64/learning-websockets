from __future__ import annotations

import asyncio
from io import BytesIO

import qrcode
from qrcode.image.svg import SvgPathImage

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .config import FRONTEND_DIR, Settings
from .logging_config import logger
from .models import MonitorState, NetworkStatus
from .services.network import network_status
from .state import MonitorStateStore, PairingStore


class PairingRequest(BaseModel):
    source: int = Field(ge=1)
    operator_name: str = Field(min_length=1, max_length=60)


def register_routes(
    app: FastAPI,
    state: MonitorStateStore,
    settings: Settings,
    pairings: PairingStore,
) -> None:

    @app.get("/")
    async def dashboard():
        return FileResponse(FRONTEND_DIR / "index.html")

    @app.get("/producer")
    async def producer_dashboard():
        return FileResponse(FRONTEND_DIR / "producer.html")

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

        token = pairings.create(pairing.source, operator_name)
        base_url = settings.public_base_url or str(request.base_url).rstrip("/")
        pair_url = base_url + f"/pair/{token}"
        qr = qrcode.make(pair_url, image_factory=SvgPathImage)
        output = BytesIO()
        qr.save(output)
        return {
            "source": pairing.source,
            "camera_label": camera_config.label,
            "operator_name": operator_name,
            "pair_url": pair_url,
            "qr_svg": output.getvalue().decode("utf-8"),
        }

    @app.get("/api/cameras")
    async def get_cameras():
        return [
            {"source": camera.source, "label": camera.label}
            for camera in settings.cameras
        ]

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

        source, operator_name = pairing
        camera_config = settings.camera(source)
        if camera_config is None:
            await websocket.close(code=1008, reason="Camera source is no longer configured")
            return
        await websocket.accept()
        logger.info(
            "Camera WebSocket connected: source=%s client=%s",
            source,
            websocket.client,
        )
        try:
            while True:
                current = pairings.find(token)
                if current is None or current[0] != source:
                    await websocket.send_json({"event": "pairing_replaced"})
                    await websocket.close(code=1008, reason="Pairing was replaced")
                    return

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
                await asyncio.sleep(0.25)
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
