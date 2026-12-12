from __future__ import annotations

import platform
import re
import subprocess
from urllib.parse import urlparse

from ..models import NetworkStatus


def _run(command: list[str]) -> str:
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout if result.returncode == 0 else ""


def _windows_wifi() -> tuple[str | None, int | None, str | None]:
    output = _run(["netsh", "wlan", "show", "interfaces"])
    if not output:
        return None, None, None

    def field(name: str) -> str | None:
        match = re.search(rf"(?mi)^\s*{re.escape(name)}\s*:\s*(.+?)\s*$", output)
        return match.group(1).strip() if match else None

    signal_text = field("Signal")
    signal_match = re.search(r"(\d{1,3})", signal_text or "")
    signal = min(100, int(signal_match.group(1))) if signal_match else None
    return field("SSID"), signal, field("Name")


def _macos_wifi() -> tuple[str | None, int | None, str | None]:
    hardware = _run(["networksetup", "-listallhardwareports"])
    device_match = re.search(
        r"(?mi)^Hardware Port:\s*(?:Wi-Fi|AirPort)\s*$\s*^Device:\s*(\S+)",
        hardware,
    )
    interface = device_match.group(1) if device_match else None
    if not interface:
        return None, None, None

    network = _run(["networksetup", "-getairportnetwork", interface])
    ssid_match = re.search(r":\s*(.+?)\s*$", network)
    ssid = ssid_match.group(1).strip() if ssid_match else None
    if ssid and "not associated" in ssid.lower():
        ssid = None

    airport = (
        "/System/Library/PrivateFrameworks/Apple80211.framework/"
        "Versions/Current/Resources/airport"
    )
    details = _run([airport, "-I"])
    rssi_match = re.search(r"(?mi)^\s*agrCtlRSSI:\s*(-?\d+)", details)
    signal = None
    if rssi_match:
        rssi = int(rssi_match.group(1))
        signal = max(0, min(100, 2 * (rssi + 100)))
    return ssid, signal, interface


def network_status(public_base_url: str, request_base_url: str) -> NetworkStatus:
    app_url = (public_base_url or request_base_url).rstrip("/")
    hostname = urlparse(app_url).hostname

    system = platform.system()
    if system == "Windows":
        ssid, signal, interface = _windows_wifi()
    elif system == "Darwin":
        ssid, signal, interface = _macos_wifi()
    else:
        ssid, signal, interface = None, None, None

    return NetworkStatus(
        wifi_ssid=ssid,
        wifi_signal_percent=signal,
        wifi_interface=interface,
        app_url=app_url,
        app_ip=hostname,
    )