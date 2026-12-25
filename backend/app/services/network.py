from __future__ import annotations

import platform
import re
import subprocess
from urllib.parse import urlsplit, urlunsplit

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


def _windows_wifi() -> tuple[str | None, int | None, str | None, str | None]:
    output = _run(["netsh", "wlan", "show", "interfaces"])
    if not output:
        return None, None, None, None

    def field(name: str) -> str | None:
        match = re.search(rf"(?mi)^\s*{re.escape(name)}\s*:\s*(.+?)\s*$", output)
        return match.group(1).strip() if match else None

    signal_text = field("Signal")
    signal_match = re.search(r"(\d{1,3})", signal_text or "")
    signal = min(100, int(signal_match.group(1))) if signal_match else None
    interface = field("Name")
    address_output = (
        _run([
            "netsh",
            "interface",
            "ipv4",
            "show",
            "addresses",
            f"name={interface}",
        ])
        if interface
        else ""
    )
    address_match = re.search(
        r"(?mi)^\s*IP Address\s*:\s*(\d{1,3}(?:\.\d{1,3}){3})\s*$",
        address_output,
    )
    address = address_match.group(1) if address_match else None
    return field("SSID"), signal, interface, address


def _macos_wifi() -> tuple[str | None, int | None, str | None, str | None]:
    hardware = _run(["networksetup", "-listallhardwareports"])
    device_match = re.search(
        r"(?mi)^Hardware Port:\s*(?:Wi-Fi|AirPort)\s*$\s*^Device:\s*(\S+)",
        hardware,
    )
    interface = device_match.group(1) if device_match else None
    if not interface:
        return None, None, None, None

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
    address = _run(["ipconfig", "getifaddr", interface]).strip() or None
    return ssid, signal, interface, address


def _app_url(
    public_base_url: str,
    request_base_url: str,
    wifi_address: str | None,
) -> str:
    if public_base_url:
        return public_base_url.rstrip("/")
    request_url = urlsplit(request_base_url)
    if not wifi_address:
        return request_base_url.rstrip("/")
    netloc = wifi_address
    if request_url.port is not None:
        netloc += f":{request_url.port}"
    return urlunsplit((
        request_url.scheme,
        netloc,
        request_url.path.rstrip("/"),
        "",
        "",
    ))


def network_status(public_base_url: str, request_base_url: str) -> NetworkStatus:
    system = platform.system()
    if system == "Windows":
        ssid, signal, interface, address = _windows_wifi()
    elif system == "Darwin":
        ssid, signal, interface, address = _macos_wifi()
    else:
        ssid, signal, interface, address = None, None, None, None

    app_url = _app_url(public_base_url, request_base_url, address)
    hostname = urlsplit(app_url).hostname

    return NetworkStatus(
        wifi_ssid=ssid,
        wifi_signal_percent=signal,
        wifi_interface=interface,
        app_url=app_url,
        app_ip=hostname,
    )