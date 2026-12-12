from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.atem.mapping import camera_status
from app.config import (
    CameraConfig,
    DeviceConfig,
    Settings,
    load_settings,
)
from app.routes import register_routes
from app.state import DeviceRegistry, MonitorStateStore, PairingStore

DEVICE_ID = "esp32-01"
DEVICE_TOKEN = "test-device-token-0001"
AUTHORIZATION = {"Authorization": f"Bearer {DEVICE_TOKEN}"}


def device_settings(
    *,
    heartbeat_interval: float = 0.1,
    device_timeout: float = 1.0,
) -> Settings:
    return Settings(
        atem_ip="192.0.2.1",
        public_base_url="http://192.0.2.2:8001",
        cameras=(
            CameraConfig(source=1, label="Camera 1"),
            CameraConfig(source=2, label="Camera 2"),
        ),
        log_level="INFO",
        devices=(
            DeviceConfig(
                device_id=DEVICE_ID,
                token=DEVICE_TOKEN,
                source=2,
            ),
        ),
        heartbeat_interval=heartbeat_interval,
        device_timeout=device_timeout,
    )


class DeviceTestApplication:
    def __init__(
        self,
        *,
        heartbeat_interval: float = 0.1,
        device_timeout: float = 1.0,
    ) -> None:
        self.settings = device_settings(
            heartbeat_interval=heartbeat_interval,
            device_timeout=device_timeout,
        )
        self.state = MonitorStateStore(self.settings.atem_ip)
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

    def close(self) -> None:
        self.client.close()

    def set_tally(
        self,
        *,
        connected: bool = True,
        tally_valid: bool = True,
        program: int | None = None,
        preview: int | None = None,
    ) -> None:
        program_camera = (
            self.settings.camera(program)
            if tally_valid and program is not None
            else None
        )
        preview_camera = (
            self.settings.camera(preview)
            if tally_valid and preview is not None
            else None
        )
        self.state.update({
            "connected": connected,
            "tally_valid": tally_valid,
            "program_source": program if tally_valid else None,
            "preview_source": preview if tally_valid else None,
            "program_label": program_camera.label if program_camera else None,
            "preview_label": preview_camera.label if preview_camera else None,
            "cameras": camera_status(
                program if tally_valid else None,
                preview if tally_valid else None,
                self.settings,
            ),
            "message": "Test state",
        })


class DeviceConfigurationTests(unittest.TestCase):
    def base_environment(self) -> dict[str, str]:
        return {
            "ATEM_IP": "192.0.2.1",
            "PUBLIC_BASE_URL": "",
            "CAMERAS_JSON": (
                '[{"source":1,"label":"First"},'
                '{"source":2,"label":"Second"}]'
            ),
            "LOG_LEVEL": "INFO",
            "ESP32_HEARTBEAT_INTERVAL_SECONDS": "5",
            "ESP32_DEVICE_TIMEOUT_SECONDS": "15",
        }

    def test_valid_device_configuration_hides_token_from_repr(self) -> None:
        environment = self.base_environment()
        environment["ESP32_DEVICES_JSON"] = (
            '[{"device_id":"esp32-01",'
            '"token":"test-device-token-0001","source":2}]'
        )
        with patch.dict(os.environ, environment, clear=True):
            loaded = load_settings()

        self.assertEqual(loaded.devices[0].device_id, "esp32-01")
        self.assertEqual(loaded.devices[0].source, 2)
        self.assertNotIn(DEVICE_TOKEN, repr(loaded))

    def test_duplicate_device_ids_are_rejected(self) -> None:
        environment = self.base_environment()
        environment["ESP32_DEVICES_JSON"] = (
            '[{"device_id":"esp32-01","token":"token-one","source":1},'
            '{"device_id":"esp32-01","token":"token-two","source":2}]'
        )
        with patch.dict(os.environ, environment, clear=True):
            with self.assertRaisesRegex(ValueError, "IDs must be unique"):
                load_settings()

    def test_duplicate_tokens_are_rejected_without_exposing_token(self) -> None:
        environment = self.base_environment()
        environment["ESP32_DEVICES_JSON"] = (
            '[{"device_id":"esp32-01","token":"duplicate-token","source":1},'
            '{"device_id":"esp32-02","token":"duplicate-token","source":2}]'
        )
        with patch.dict(os.environ, environment, clear=True):
            with self.assertRaises(ValueError) as raised:
                load_settings()

        self.assertNotIn("duplicate-token", str(raised.exception))

    def test_whitespace_only_token_is_rejected(self) -> None:
        environment = self.base_environment()
        environment["ESP32_DEVICES_JSON"] = (
            '[{"device_id":"esp32-01","token":"   ","source":1}]'
        )
        with patch.dict(os.environ, environment, clear=True):
            with self.assertRaisesRegex(ValueError, "non-empty token"):
                load_settings()

    def test_unconfigured_camera_source_is_rejected(self) -> None:
        environment = self.base_environment()
        environment["ESP32_DEVICES_JSON"] = (
            '[{"device_id":"esp32-01","token":"token-one","source":9}]'
        )
        with patch.dict(os.environ, environment, clear=True):
            with self.assertRaisesRegex(ValueError, "configured camera source"):
                load_settings()

    def test_timeout_must_be_greater_than_twice_interval(self) -> None:
        environment = self.base_environment()
        environment["ESP32_HEARTBEAT_INTERVAL_SECONDS"] = "5"
        environment["ESP32_DEVICE_TIMEOUT_SECONDS"] = "10"
        with patch.dict(os.environ, environment, clear=True):
            with self.assertRaisesRegex(ValueError, "greater than twice"):
                load_settings()


class DeviceRegistryTests(unittest.TestCase):
    def test_older_connection_cannot_disconnect_newer_connection(self) -> None:
        registry = DeviceRegistry(device_settings().devices)
        self.assertTrue(registry.connect(DEVICE_ID, "old", None, now=1))
        self.assertTrue(registry.connect(DEVICE_ID, "new", None, now=2))

        self.assertFalse(registry.disconnect(DEVICE_ID, "old"))
        status = registry.snapshot(DEVICE_ID)
        self.assertIsNotNone(status)
        assert status is not None
        self.assertTrue(status.connected)
        self.assertEqual(status.connection_id, "new")

        self.assertTrue(registry.disconnect(DEVICE_ID, "new"))
        disconnected = registry.snapshot(DEVICE_ID)
        self.assertIsNotNone(disconnected)
        assert disconnected is not None
        self.assertFalse(disconnected.connected)

    def test_snapshots_return_all_configured_devices(self) -> None:
        registry = DeviceRegistry(device_settings().devices)

        statuses = registry.snapshots()

        self.assertEqual(len(statuses), 1)
        self.assertEqual(statuses[0].device_id, DEVICE_ID)
        self.assertEqual(statuses[0].assigned_source, 2)


class DeviceWebSocketTests(unittest.TestCase):
    def setUp(self) -> None:
        self.application = DeviceTestApplication()

    def tearDown(self) -> None:
        self.application.close()

    def receive_initial(self) -> dict[str, object]:
        with self.application.client.websocket_connect(
            f"/ws/device/{DEVICE_ID}",
            headers=AUTHORIZATION,
        ) as websocket:
            return websocket.receive_json()

    def assert_initial_state(
        self,
        expected_state: str,
        *,
        program: bool,
        preview: bool,
        tally_valid: bool = True,
    ) -> None:
        message = self.receive_initial()
        self.assertEqual(message["type"], "tally")
        self.assertEqual(message["version"], 1)
        self.assertEqual(message["sequence"], 1)
        self.assertEqual(message["device_id"], DEVICE_ID)
        self.assertEqual(message["source"], 2)
        self.assertEqual(message["camera_label"], "Camera 2")
        self.assertEqual(message["tally_valid"], tally_valid)
        self.assertEqual(message["program"], program)
        self.assertEqual(message["preview"], preview)
        self.assertEqual(message["state"], expected_state)

    def test_valid_authentication_delivers_initial_tally(self) -> None:
        self.application.set_tally(program=1, preview=1)
        self.assert_initial_state("off", program=False, preview=False)

    def test_device_monitor_lists_configured_device_without_secrets(self) -> None:
        response = self.application.client.get("/api/devices")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["heartbeat_interval_seconds"], 0.1)
        self.assertEqual(payload["timeout_seconds"], 1.0)
        self.assertEqual(payload["devices"], [{
            "device_id": DEVICE_ID,
            "source": 2,
            "camera_label": "Camera 2",
            "connected": False,
            "heartbeat_age_seconds": None,
            "connected_at": None,
            "remote_address": None,
        }])
        self.assertNotIn(DEVICE_TOKEN, response.text)
        self.assertNotIn("connection_id", response.text)

    def test_device_monitor_page_is_available(self) -> None:
        response = self.application.client.get("/devices")

        self.assertEqual(response.status_code, 200)
        self.assertIn("ESP device monitor", response.text)

    def test_invalid_token_is_rejected_before_acceptance(self) -> None:
        with self.assertRaises(WebSocketDisconnect) as raised:
            with self.application.client.websocket_connect(
                f"/ws/device/{DEVICE_ID}",
                headers={"Authorization": "Bearer invalid-token"},
            ):
                pass
        self.assertEqual(raised.exception.code, 1008)

    def test_unknown_device_is_rejected_before_acceptance(self) -> None:
        with self.assertRaises(WebSocketDisconnect) as raised:
            with self.application.client.websocket_connect(
                "/ws/device/unknown-device",
                headers=AUTHORIZATION,
            ):
                pass
        self.assertEqual(raised.exception.code, 1008)

    def test_program_state(self) -> None:
        self.application.set_tally(program=2, preview=1)
        self.assert_initial_state("program", program=True, preview=False)

    def test_preview_state(self) -> None:
        self.application.set_tally(program=1, preview=2)
        self.assert_initial_state("preview", program=False, preview=True)

    def test_both_state_preserves_independent_flags(self) -> None:
        self.application.set_tally(program=2, preview=2)
        self.assert_initial_state("both", program=True, preview=True)

    def test_off_state_requires_valid_connected_tally(self) -> None:
        self.application.set_tally(program=1, preview=1)
        message = self.receive_initial()
        self.assertTrue(message["atem_connected"])
        self.assertTrue(message["tally_valid"])
        self.assertEqual(message["state"], "off")

    def test_invalid_tally_state_is_disconnected(self) -> None:
        self.application.set_tally(
            connected=True,
            tally_valid=False,
        )
        self.assert_initial_state(
            "disconnected",
            program=False,
            preview=False,
            tally_valid=False,
        )

    def test_atem_unavailable_state_is_disconnected(self) -> None:
        self.application.set_tally(
            connected=False,
            tally_valid=False,
        )
        message = self.receive_initial()
        self.assertFalse(message["atem_connected"])
        self.assertFalse(message["tally_valid"])
        self.assertEqual(message["state"], "disconnected")

    def test_tally_update_is_sent_after_state_change(self) -> None:
        self.application.set_tally(program=1, preview=1)
        with self.application.client.websocket_connect(
            f"/ws/device/{DEVICE_ID}",
            headers=AUTHORIZATION,
        ) as websocket:
            self.assertEqual(websocket.receive_json()["state"], "off")
            self.application.set_tally(program=2, preview=1)
            update = websocket.receive_json()

        self.assertEqual(update["sequence"], 2)
        self.assertEqual(update["state"], "program")
        self.assertTrue(update["program"])
        self.assertFalse(update["preview"])

    def test_heartbeat_is_acknowledged(self) -> None:
        self.application.set_tally(program=1, preview=1)
        with self.application.client.websocket_connect(
            f"/ws/device/{DEVICE_ID}",
            headers=AUTHORIZATION,
        ) as websocket:
            websocket.receive_json()
            websocket.send_json({
                "type": "heartbeat",
                "version": 1,
                "sequence": 17,
                "uptime_ms": 184200,
            })
            acknowledgement = websocket.receive_json()

        self.assertEqual(acknowledgement, {
            "type": "heartbeat_ack",
            "version": 1,
            "sequence": 17,
        })

    def test_invalid_heartbeat_is_rejected(self) -> None:
        self.application.set_tally(program=1, preview=1)
        with self.application.client.websocket_connect(
            f"/ws/device/{DEVICE_ID}",
            headers=AUTHORIZATION,
        ) as websocket:
            websocket.receive_json()
            websocket.send_json({
                "type": "heartbeat",
                "version": 1,
                "sequence": 0,
                "uptime_ms": 0,
            })
            with self.assertRaises(WebSocketDisconnect) as raised:
                websocket.receive_json()

        self.assertEqual(raised.exception.code, 1002)

    def test_replayed_heartbeat_sequence_is_rejected(self) -> None:
        self.application.set_tally(program=1, preview=1)
        with self.application.client.websocket_connect(
            f"/ws/device/{DEVICE_ID}",
            headers=AUTHORIZATION,
        ) as websocket:
            websocket.receive_json()
            heartbeat = {
                "type": "heartbeat",
                "version": 1,
                "sequence": 1,
                "uptime_ms": 100,
            }
            websocket.send_json(heartbeat)
            websocket.receive_json()
            websocket.send_json(heartbeat)
            with self.assertRaises(WebSocketDisconnect) as raised:
                websocket.receive_json()

        self.assertEqual(raised.exception.code, 1002)

    def test_heartbeat_timeout_disconnects_device(self) -> None:
        self.application.close()
        self.application = DeviceTestApplication(
            heartbeat_interval=0.01,
            device_timeout=0.03,
        )
        self.application.set_tally(program=1, preview=1)

        with self.application.client.websocket_connect(
            f"/ws/device/{DEVICE_ID}",
            headers=AUTHORIZATION,
        ) as websocket:
            websocket.receive_json()
            with self.assertRaises(WebSocketDisconnect) as raised:
                websocket.receive_json()

        self.assertEqual(raised.exception.code, 4001)
        status = self.application.devices.snapshot(DEVICE_ID)
        self.assertIsNotNone(status)
        assert status is not None
        self.assertFalse(status.connected)

    def test_device_can_reconnect(self) -> None:
        self.application.set_tally(program=2, preview=1)
        for _ in range(2):
            with self.application.client.websocket_connect(
                f"/ws/device/{DEVICE_ID}",
                headers=AUTHORIZATION,
            ) as websocket:
                self.assertEqual(websocket.receive_json()["sequence"], 1)
                status = self.application.devices.snapshot(DEVICE_ID)
                self.assertIsNotNone(status)
                assert status is not None
                self.assertTrue(status.connected)

            status = self.application.devices.snapshot(DEVICE_ID)
            self.assertIsNotNone(status)
            assert status is not None
            self.assertFalse(status.connected)

    def test_new_connection_replaces_old_connection_safely(self) -> None:
        self.application.set_tally(program=2, preview=1)
        with self.application.client.websocket_connect(
            f"/ws/device/{DEVICE_ID}",
            headers=AUTHORIZATION,
        ) as old_websocket:
            old_websocket.receive_json()
            with self.application.client.websocket_connect(
                f"/ws/device/{DEVICE_ID}",
                headers=AUTHORIZATION,
            ) as new_websocket:
                new_websocket.receive_json()
                with self.assertRaises(WebSocketDisconnect) as raised:
                    old_websocket.receive_json()
                self.assertEqual(raised.exception.code, 4002)
                status = self.application.devices.snapshot(DEVICE_ID)
                self.assertIsNotNone(status)
                assert status is not None
                self.assertTrue(status.connected)


if __name__ == "__main__":
    unittest.main()
