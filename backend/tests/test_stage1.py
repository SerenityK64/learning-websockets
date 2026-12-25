from __future__ import annotations

import os
import threading
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.atem.client import ATEMClient
from app.atem.mapping import camera_status
from app.config import CameraConfig, Settings, load_settings
from app.routes import register_routes
from app.services.monitor import start_monitor
from app.services.network import network_status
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


class NetworkStatusTests(unittest.TestCase):
    @patch(
        "app.services.network._macos_wifi",
        return_value=("Production Wi-Fi", 80, "en1", "172.16.100.62"),
    )
    @patch("app.services.network.platform.system", return_value="Darwin")
    def test_empty_public_url_uses_active_wifi_address(
        self,
        _system,
        _wifi,
    ) -> None:
        status = network_status("", "http://127.0.0.1:8001/")

        self.assertEqual(status.app_url, "http://172.16.100.62:8001")
        self.assertEqual(status.app_ip, "172.16.100.62")

    @patch(
        "app.services.network._macos_wifi",
        return_value=("Production Wi-Fi", 80, "en1", "172.16.100.62"),
    )
    @patch("app.services.network.platform.system", return_value="Darwin")
    def test_explicit_public_url_remains_an_override(
        self,
        _system,
        _wifi,
    ) -> None:
        status = network_status(
            "https://tally.example.test",
            "http://127.0.0.1:8001/",
        )

        self.assertEqual(status.app_url, "https://tally.example.test")
        self.assertEqual(status.app_ip, "tally.example.test")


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

    def create_pairing(
        self,
        *,
        source: int = 5,
        operator_name: str = "Operator",
    ) -> dict[str, object]:
        response = self.client.post(
            "/api/pairings",
            json={"source": source, "operator_name": operator_name},
        )
        self.assertEqual(response.status_code, 200)
        return response.json()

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

    def test_existing_pairing_qr_reuses_current_token(self) -> None:
        created = self.create_pairing()

        existing = self.client.get("/api/pairings/5")

        self.assertEqual(existing.status_code, 200)
        self.assertEqual(existing.json()["pair_url"], created["pair_url"])

    def test_pairing_status_tracks_multiple_viewer_sessions(self) -> None:
        pairing = self.create_pairing()
        token = str(pairing["pair_url"]).rsplit("/", 1)[-1]

        with (
            self.client.websocket_connect(f"/ws/camera/{token}") as first,
            self.client.websocket_connect(f"/ws/camera/{token}") as second,
        ):
            first.receive_json()
            second.receive_json()
            first.send_json({"type": "heartbeat", "sequence": 1})
            second.send_json({"type": "heartbeat", "sequence": 1})
            self.assertEqual(first.receive_json()["event"], "heartbeat_ack")
            self.assertEqual(second.receive_json()["event"], "heartbeat_ack")

            status = self.client.get("/api/pairings")

            self.assertEqual(status.status_code, 200)
            pairings = status.json()
            self.assertEqual(len(pairings), 1)
            self.assertEqual(pairings[0]["source"], 5)
            self.assertEqual(pairings[0]["operator_name"], "Operator")
            self.assertEqual(len(pairings[0]["sessions"]), 2)
            self.assertTrue(all(
                session["connected"]
                for session in pairings[0]["sessions"]
            ))
            self.assertEqual(
                len({
                    session["connection_id"]
                    for session in pairings[0]["sessions"]
                }),
                2,
            )
            self.assertNotIn(token, status.text)

        status = self.client.get("/api/pairings").json()
        self.assertTrue(all(
            not session["connected"]
            for session in status[0]["sessions"]
        ))

    def test_new_operator_replaces_token_and_viewer_sessions(self) -> None:
        pairing = self.create_pairing(operator_name="First operator")
        token = str(pairing["pair_url"]).rsplit("/", 1)[-1]

        with self.client.websocket_connect(
            f"/ws/camera/{token}",
        ) as websocket:
            websocket.receive_json()
            replacement = self.create_pairing(operator_name="New operator")
            while True:
                replaced_message = websocket.receive_json()
                if replaced_message.get("event") == "pairing_replaced":
                    break

        self.assertEqual(replaced_message, {"event": "pairing_replaced"})
        self.assertNotEqual(replacement["pair_url"], pairing["pair_url"])
        status = self.client.get("/api/pairings").json()
        self.assertEqual(status[0]["operator_name"], "New operator")
        self.assertEqual(status[0]["sessions"], [])

    def test_operator_session_times_out_without_browser_heartbeat(self) -> None:
        pairing = self.create_pairing()
        token = str(pairing["pair_url"]).rsplit("/", 1)[-1]

        with patch(
            "app.routes.OPERATOR_HEARTBEAT_TIMEOUT_SECONDS",
            0.03,
        ):
            with self.client.websocket_connect(
                f"/ws/camera/{token}",
            ) as websocket:
                websocket.receive_json()
                with self.assertRaises(WebSocketDisconnect) as raised:
                    while True:
                        websocket.receive_json()

        self.assertEqual(raised.exception.code, 4001)
        status = self.client.get("/api/pairings").json()
        self.assertFalse(status[0]["sessions"][0]["connected"])


if __name__ == "__main__":
    unittest.main()
