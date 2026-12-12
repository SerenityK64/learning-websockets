from __future__ import annotations

import os
import platform
import shutil
import socket
import subprocess
import sys
import time
import threading
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
VENV = BACKEND / ".venv"
IS_WINDOWS = platform.system() == "Windows"
PYTHON = VENV / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")
PIP = VENV / ("Scripts/pip.exe" if IS_WINDOWS else "bin/pip")


def say(message: str) -> None:
    print(message, flush=True)


def local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def main() -> int:
    if sys.version_info < (3, 10):
        say("Python 3.10 or newer is required. Install Python and reopen this launcher.")
        input("Press Enter to close...")
        return 1

    env_file = BACKEND / ".env"
    example = BACKEND / ".env.example"
    if not env_file.exists():
        shutil.copy2(example, env_file)
        say("Created backend/.env from the example configuration.")
        say("Before using the ATEM connection, edit backend/.env and set ATEM_IP.")

    if not VENV.exists():
        say("First launch: preparing the application's private Python environment...")
        result = subprocess.run([sys.executable, "-m", "venv", str(VENV)])
        if result.returncode:
            say("Could not create the Python environment.")
            input("Press Enter to close...")
            return result.returncode

    marker = VENV / ".dependencies-installed"
    if not marker.exists():
        say("Installing application dependencies. This happens only on first launch.")
        result = subprocess.run([str(PYTHON), "-m", "pip", "install", "--upgrade", "pip"])
        if result.returncode:
            say("Could not prepare pip. Check your internet connection and try again.")
            input("Press Enter to close...")
            return result.returncode
        result = subprocess.run([str(PYTHON), "-m", "pip", "install", "-r", str(BACKEND / "requirements.txt")])
        if result.returncode:
            say("Dependency installation failed. Check your internet connection and try again.")
            input("Press Enter to close...")
            return result.returncode
        marker.write_text("installed\n", encoding="utf-8")

    host_ip = local_ip()
    url = "http://127.0.0.1:8000"
    say("")
    say("ATEM Tally is starting...")
    say(f"On this computer: {url}")
    say(f"On another device on the same Wi-Fi/LAN: http://{host_ip}:8000")
    say("Keep this window open while the application is in use.")
    say("Press Ctrl+C (or close this window) to stop the application.")
    say("")

    def open_browser() -> None:
        time.sleep(2)
        webbrowser.open(url)

    threading.Thread(target=open_browser, daemon=True).start()
    try:
        return subprocess.call([
            str(PYTHON), "-m", "uvicorn", "main:app",
            "--host", "0.0.0.0", "--port", "8000",
        ], cwd=str(BACKEND))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
