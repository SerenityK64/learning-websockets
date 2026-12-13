from __future__ import annotations

import csv
import hashlib
import json
import platform
import shutil
import socket
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
VENV = BACKEND / ".venv"
IS_WINDOWS = platform.system() == "Windows"
PYTHON = VENV / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")
REQUIREMENTS = BACKEND / "requirements.txt"
PORT = 8001
LOCAL_URL = f"http://127.0.0.1:{PORT}"


def say(message: str) -> None:
    print(message, flush=True)


def local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def requirements_fingerprint() -> str:
    return hashlib.sha256(REQUIREMENTS.read_bytes()).hexdigest()


def atem_tally_is_running() -> bool:
    try:
        with urllib.request.urlopen(f"{LOCAL_URL}/openapi.json", timeout=1) as response:
            document = json.load(response)
            return (
                response.status == 200
                and document.get("info", {}).get("title") == "ATEM Tally"
            )
    except (OSError, ValueError, urllib.error.URLError):
        return False


def port_is_available() -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("0.0.0.0", PORT))
        return True
    except OSError:
        return False


def port_owner() -> tuple[str | None, str | None]:
    try:
        if IS_WINDOWS:
            result = subprocess.run(
                ["netstat", "-ano", "-p", "tcp"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            for line in result.stdout.splitlines():
                fields = line.split()
                if (
                    len(fields) >= 5
                    and fields[0].upper() == "TCP"
                    and fields[1].endswith(f":{PORT}")
                    and fields[-2].upper() == "LISTENING"
                ):
                    pid = fields[-1]
                    task = subprocess.run(
                        ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                        capture_output=True,
                        text=True,
                        timeout=5,
                        check=False,
                    )
                    rows = list(csv.reader(task.stdout.splitlines()))
                    name = rows[0][0] if rows and rows[0] else None
                    return pid, name
        else:
            result = subprocess.run(
                ["lsof", "-nP", f"-iTCP:{PORT}", "-sTCP:LISTEN", "-Fpc"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            pid = None
            name = None
            for line in result.stdout.splitlines():
                if line.startswith("p") and pid is None:
                    pid = line[1:]
                elif line.startswith("c") and name is None:
                    name = line[1:]
            return pid, name
    except (OSError, subprocess.SubprocessError):
        pass
    return None, None


def report_port_conflict() -> None:
    pid, name = port_owner()
    say("")
    say(f"Port {PORT} is already being used by another application.")
    if name:
        say(f"Application: {name}")
    if pid:
        say(f"Process ID: {pid}")
        stop_command = f"taskkill /PID {pid}" if IS_WINDOWS else f"kill {pid}"
        say("Close that application normally if possible.")
        say(f"After confirming it is safe to stop, you can run: {stop_command}")
    else:
        say("Close the application using that port, then try again.")
    say("ATEM Tally did not start.")


def environment_is_healthy() -> bool:
    try:
        imports = subprocess.run(
            [
                str(PYTHON),
                "-c",
                "import fastapi, pydantic, uvicorn, PyATEMMax, dotenv, qrcode",
            ],
            capture_output=True,
            timeout=30,
            check=False,
        )
        if imports.returncode:
            return False
        dependency_check = subprocess.run(
            [str(PYTHON), "-m", "pip", "check"],
            capture_output=True,
            timeout=30,
            check=False,
        )
        return dependency_check.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def server_is_ready() -> bool:
    return atem_tally_is_running()


def open_browser_when_ready() -> None:
    for _ in range(60):
        if server_is_ready():
            webbrowser.open(LOCAL_URL)
            return
        threading.Event().wait(0.5)
    say(f"The server did not become ready. Open {LOCAL_URL} after checking this window.")


def main() -> int:
    if sys.version_info < (3, 10):
        say("Python 3.10 or newer is required. Install Python and reopen this launcher.")
        return 1

    if atem_tally_is_running():
        say(f"ATEM Tally is already running at {LOCAL_URL}")
        webbrowser.open(LOCAL_URL)
        return 0

    if not port_is_available():
        report_port_conflict()
        return 1

    env_file = BACKEND / ".env"
    example = BACKEND / ".env.example"
    if not env_file.exists():
        shutil.copy2(example, env_file)
        say("Created backend/.env from the example configuration.")
        say("Before using the ATEM connection, edit backend/.env and set ATEM_IP.")

    if not PYTHON.exists():
        if VENV.exists():
            say("Replacing an environment created for a different operating system...")
            shutil.rmtree(VENV)
        say("First launch: preparing the application's private Python environment...")
        result = subprocess.run([sys.executable, "-m", "venv", str(VENV)])
        if result.returncode:
            say("Could not create the Python environment.")
            return result.returncode

    marker = VENV / ".requirements-fingerprint"
    fingerprint = requirements_fingerprint()
    installed_fingerprint = (
        marker.read_text(encoding="utf-8").strip() if marker.exists() else ""
    )
    if installed_fingerprint != fingerprint or not environment_is_healthy():
        say("Preparing application dependencies. This may take a few minutes.")
        result = subprocess.run([str(PYTHON), "-m", "pip", "install", "--upgrade", "pip"])
        if result.returncode:
            say("Could not prepare pip. Check your internet connection and try again.")
            return result.returncode
        result = subprocess.run(
            [str(PYTHON), "-m", "pip", "install", "-r", str(REQUIREMENTS)]
        )
        if result.returncode:
            say("Dependency installation failed. Check your internet connection and try again.")
            return result.returncode
        marker.write_text(f"{fingerprint}\n", encoding="utf-8")

    host_ip = local_ip()
    say("")
    say("ATEM Tally is starting...")
    say(f"On this computer: {LOCAL_URL}")
    say(f"On another device on the same Wi-Fi/LAN: http://{host_ip}:{PORT}")
    say("Keep this window open while the application is in use.")
    say("Press Ctrl+C (or close this window) to stop the application.")
    say("")

    threading.Thread(target=open_browser_when_ready, daemon=True).start()
    try:
        result = subprocess.call(
            [
                str(PYTHON),
                "-m",
                "uvicorn",
                "main:app",
                "--host",
                "0.0.0.0",
                "--port",
                str(PORT),
            ],
            cwd=str(BACKEND),
        )
    except KeyboardInterrupt:
        return 0
    if result:
        say("")
        say("ATEM Tally could not start. Review the error shown above.")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
