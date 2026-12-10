from __future__ import annotations

import os
import threading
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.atem.client import ATEMClient
from app.atem.mapping import camera_status
from app.config import CameraConfig, Settings, load_settings
from app.routes import register_routes
from app.services.monitor import start_monitor
from app.state import DeviceRegistry, MonitorStateStore, PairingStore


def settings(cameras: tuple[CameraConfig, ...] | None = None) -> Settings:
    return Settings(
        atem_ip="192.0.2.1",
        public_base_url="http://192.0.2.2:8001",
        cameras=cameras or (
            CameraConfig(source=1, label="Camera 1"),
            CameraConfig(source=2, label="Camera 2"),
        ),
        log_level="INFO",
    )


class VideoSource:
    def __init__(self, value: int) -> None:
        self.value = value


class InputState:
    def __init__(self, value: int) -> None:
        self.videoSource = VideoSource(value)


class FakeSwitcher:
    def __init__(
        self,
        *,
        connected: bool = True,
        program: int = 1,
        preview: int = 2,
    ) -> None:
        self.connected = connected
        self.programInput = [InputState(program)]
        self.previewInput = [InputState(preview)]
        self.connect_called = threading.Event()
        self.disconnect_called = threading.Event()
        self.log_level: int | None = None
        self.socket_log_level: int | None = None
        self.connected_ip: str | None = None

    def setLogLevel(self, level: int) -> None:
        self.log_level = level

    def setSocketLogLevel(self, level: int) -> None:
        self.socket_log_level = level

    def connect(self, ip: str) -> None:
        self.connected_ip = ip
        self.connect_called.set()

    def disconnect(self) -> None:
        self.disconnect_called.set()


class ATEMStateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = settings()
        self.state = MonitorStateStore(self.settings.atem_ip)
        self.client = ATEMClient(self.settings, self.state)

    def test_disconnect_clears_entire_tally_without_removing_cameras(self) -> None:
        self.state.update({
            "connected": True,
            "tally_valid": True,
            "program_source": 1,
            "preview_source": 2,
            "program_label": "Camera 1",
            "preview_label": "Camera 2",
            "cameras": camera_status(1, 2, self.settings),
            "message": "Connected",
        })
        self.client.switcher = FakeSwitcher(connected=False)

        self.client._read_state()

        snapshot = self.state.snapshot()
        self.assertFalse(snapshot.connected)
        self.assertFalse(snapshot.tally_valid)
        self.assertIsNone(snapshot.program_source)
        self.assertIsNone(snapshot.preview_source)
        self.assertIsNone(snapshot.program_label)
        self.assertIsNone(snapshot.preview_label)
        self.assertEqual(len(snapshot.cameras), 2)
        self.assertTrue(all(not camera.on_air for camera in snapshot.cameras))
        self.assertTrue(all(not camera.preview for camera in snapshot.cameras))

    def test_read_error_clears_tally_but_retains_connection(self) -> None:
        switcher = FakeSwitcher()
        switcher.programInput = []
        self.client.switcher = switcher

        with patch("app.atem.client.logger.exception"):
            self.client._read_state()

        snapshot = self.state.snapshot()
        self.assertTrue(snapshot.connected)
        self.assertFalse(snapshot.tally_valid)
        self.assertIsNone(snapshot.program_source)
        self.assertIsNone(snapshot.preview_source)
        self.assertEqual(len(snapshot.cameras), 2)
        self.assertTrue(all(not camera.on_air for camera in snapshot.cameras))
        self.assertTrue(all(not camera.preview for camera in snapshot.cameras))

    def test_program_and_preview_are_independent(self) -> None:
        self.client.switcher = FakeSwitcher(program=1, preview=2)

        self.client._read_state()

        snapshot = self.state.snapshot()
        self.assertTrue(snapshot.tally_valid)
        self.assertTrue(snapshot.cameras[0].on_air)
        self.assertFalse(snapshot.cameras[0].preview)
        self.assertFalse(snapshot.cameras[1].on_air)
        self.assertTrue(snapshot.cameras[1].preview)

    def test_program_and_preview_can_both_be_true(self) -> None:
        self.client.switcher = FakeSwitcher(program=2, preview=2)

        self.client._read_state()

        camera = self.state.snapshot().cameras[1]
        self.assertTrue(camera.on_air)
        self.assertTrue(camera.preview)


class CameraMappingTests(unittest.TestCase):
    def test_legacy_configuration_remains_sequential(self) -> None:
        environment = {
            "ATEM_IP": "192.0.2.1",
            "PUBLIC_BASE_URL": "",
            "CAMERA_COUNT": "2",
            "CAMERA_LABELS": "First,Second",
            "LOG_LEVEL": "INFO",
        }
        with patch.dict(os.environ, environment, clear=True):
            loaded = load_settings()

        self.assertEqual(
            loaded.cameras,
            (
                CameraConfig(source=1, label="First"),
                CameraConfig(source=2, label="Second"),
            ),
        )

    def test_explicit_configuration_supports_sparse_sources(self) -> None:
        environment = {
            "ATEM_IP": "192.0.2.1",
            "PUBLIC_BASE_URL": "",
            "CAMERAS_JSON": (
                '[{"source":1,"label":"First"},'
                '{"source":5,"label":"Fifth"}]'
            ),
            "LOG_LEVEL": "INFO",
        }
        with patch.dict(os.environ, environment, clear=True):
            loaded = load_settings()

        statuses = camera_status(5, 1, loaded)
        self.assertEqual([camera.source for camera in statuses], [1, 5])
        self.assertTrue(statuses[0].preview)
        self.assertTrue(statuses[1].on_air)


class MonitorLifecycleTests(unittest.TestCase):
    def test_stop_signal_ends_thread_and_disconnects_switcher(self) -> None:
        fake_switcher = FakeSwitcher(connected=False)
        stop_event = threading.Event()
        state = MonitorStateStore("192.0.2.1")

        with patch(
            "app.atem.client.PyATEMMax.ATEMMax",
            return_value=fake_switcher,
        ):
            client, thread = start_monitor(settings(), state, stop_event)
            self.assertIsInstance(client, ATEMClient)
            self.assertTrue(fake_switcher.connect_called.wait(1))
            stop_event.set()
            thread.join(1)

        self.assertFalse(thread.is_alive())
        self.assertTrue(fake_switcher.disconnect_called.is_set())


class APICompatibilityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = settings((
            CameraConfig(source=1, label="First"),
            CameraConfig(source=5, label="Fifth"),
        ))
        self.state = MonitorStateStore(self.settings.atem_ip)
        self.state.update({
            "connected": True,
            "tally_valid": True,
            "program_source": 5,
            "preview_source": 1,
            "program_label": "Fifth",
            "preview_label": "First",
            "cameras": camera_status(5, 1, self.settings),
            "message": "Connected",
        })
        self.pairings = PairingStore()
        self.devices = DeviceRegistry(self.settings.devices)
        app = FastAPI()
        register_routes(
            app,
            self.state,
            self.settings,
            self.pairings,
            self.devices,
        )
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.client.close()

    def test_http_and_websocket_contracts_remain_compatible(self) -> None:
        status = self.client.get("/api/status")
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["program_source"], 5)
        self.assertTrue(status.json()["tally_valid"])

        cameras = self.client.get("/api/cameras")
        self.assertEqual(cameras.json(), [
            {"source": 1, "label": "First"},
            {"source": 5, "label": "Fifth"},
        ])

        invalid = self.client.post(
            "/api/pairings",
            json={"source": 2, "operator_name": "Operator"},
        )
        self.assertEqual(invalid.status_code, 400)

        pairing = self.client.post(
            "/api/pairings",
            json={"source": 5, "operator_name": "Operator"},
        )
        self.assertEqual(pairing.status_code, 200)
        self.assertEqual(pairing.json()["camera_label"], "Fifth")
        token = pairing.json()["pair_url"].rsplit("/", 1)[-1]

        with self.client.websocket_connect("/ws") as websocket:
            producer_message = websocket.receive_json()
        self.assertEqual(producer_message["program_source"], 5)

        with self.client.websocket_connect(
            f"/ws/camera/{token}",
        ) as websocket:
            camera_message = websocket.receive_json()
        self.assertEqual(camera_message, {
            "operator_name": "Operator",
            "camera_label": "Fifth",
            "connected": True,
            "status": "program",
            "message": "Connected",
        })


if __name__ == "__main__":
    unittest.main()
