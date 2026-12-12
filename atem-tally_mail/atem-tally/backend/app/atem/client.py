from __future__ import annotations

import logging
import threading
from typing import Any

import PyATEMMax

from ..config import Settings
from ..state import MonitorStateStore
from .mapping import camera_status, source_label

logger = logging.getLogger(__name__)


class ATEMClient:
    def __init__(self, settings: Settings, state: MonitorStateStore) -> None:
        self.settings = settings
        self.state = state
        self.switcher: Any = None

    def run(self, stop_event: threading.Event) -> None:
        if not self.settings.atem_ip:
            self._clear_tally(False, "ATEM_IP is missing.")
            logger.error("ATEM_IP is missing; ATEM monitor will not start")
            return

        try:
            self.switcher = PyATEMMax.ATEMMax()
            log_level = getattr(logging, self.settings.log_level, logging.INFO)
            self.switcher.setLogLevel(log_level)
            self.switcher.setSocketLogLevel(log_level)
            logger.info("Connecting to ATEM at %s", self.settings.atem_ip)
            self.switcher.connect(self.settings.atem_ip)

            while not stop_event.is_set():
                self._read_state()
                if stop_event.wait(0.15):
                    break
        except Exception:
            self._clear_tally(
                False,
                "ATEM connection failed; check the logs.",
            )
            logger.exception("ATEM connection error")
        finally:
            if self.switcher is not None:
                try:
                    self.switcher.disconnect()
                except Exception:
                    logger.exception("Failed to disconnect from ATEM")

    def _read_state(self) -> None:
        connected = bool(getattr(self.switcher, "connected", False))
        if not connected:
            self._clear_tally(
                False,
                "Waiting for ATEM connection / initial state snapshot...",
            )
            return

        try:
            program = self.switcher.programInput[0].videoSource
            preview = self.switcher.previewInput[0].videoSource
            program_value = int(program.value)
            preview_value = int(preview.value)
            self.state.update({
                "connected": True,
                "tally_valid": True,
                "switcher_ip": self.settings.atem_ip,
                "program_source": program_value,
                "preview_source": preview_value,
                "program_label": source_label(program_value, self.settings),
                "preview_label": source_label(preview_value, self.settings),
                "cameras": camera_status(
                    program_value,
                    preview_value,
                    self.settings,
                ),
                "message": "Connected. Monitoring Program and Preview.",
            })
        except Exception:
            self._clear_tally(
                True,
                "Connected, but could not read switcher state; check the logs.",
            )
            logger.exception("Failed to read ATEM switcher state")

    def _clear_tally(self, connected: bool, message: str) -> None:
        self.state.update({
            "connected": connected,
            "tally_valid": False,
            "switcher_ip": self.settings.atem_ip or None,
            "program_source": None,
            "preview_source": None,
            "program_label": None,
            "preview_label": None,
            "cameras": camera_status(None, None, self.settings),
            "message": message,
        })