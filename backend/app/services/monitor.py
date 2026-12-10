from __future__ import annotations

import threading

from ..atem.client import ATEMClient
from ..config import Settings
from ..state import MonitorStateStore


def start_monitor(
    settings: Settings,
    state: MonitorStateStore,
    stop_event: threading.Event,
) -> tuple[ATEMClient, threading.Thread]:
    client = ATEMClient(settings, state)
    thread = threading.Thread(
        target=client.run,
        args=(stop_event,),
        name="atem-tally-monitor",
        daemon=True,
    )
    thread.start()
    return client, thread