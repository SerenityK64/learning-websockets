# ATEM Tally

Read-only, responsive browser dashboard for the Blackmagic ATEM 1 M/E Production Studio 4K. It displays Program (on-air) and Preview sources for the first M/E bus.

## Why This Project Exists

This repository is a learning proof of concept built around a real live-production problem. Our ATEM receives feeds from several camera brands, but only the Blackmagic cameras have built-in tally indicators. Operators using Sony, Canon, and other cameras still need a clear indication of whether their camera is on Program, on Preview, or inactive.

Tally is a useful problem for learning because its core rules are simple, existing systems provide useful reference points, and the result is immediately valuable in a real production environment. The project is intended to remain open source so that the implementation, experiments, and lessons can help others working with mixed-camera setups.

## What We Are Learning

The dashboard is not the final product; it is the producer-facing part of a larger experiment. We are using it to learn and demonstrate:

- How to read live state from a hardware switcher over a dedicated network.
- How one computer can communicate with an ATEM on Ethernet while serving phones over Wi-Fi on a different subnet.
- How WebSockets provide persistent, low-latency updates without repeated HTTP polling.
- How to map ATEM input sources to human-readable camera identities.
- How QR codes can pair a camera operator with an individual tally view on the local network.
- How connection loss, reconnection, and device state should be represented safely.
- How the same message contract can later support embedded clients such as ESP32 devices.

Latency is the primary constraint, followed by implementation complexity. New components should earn their place by improving reliability or capability without adding unnecessary delay.

## System Vision

The current proof of concept uses a phone as the camera operator's tally device. The producer selects a camera and operator, generates a QR code, and the phone opens a camera-specific WebSocket view. The whole phone screen represents the tally state:

- Red: Program / on air
- Green: Preview / next
- Off or neutral: inactive
- Yellow: disconnected
- Blue: connecting

The planned hardware version replaces the phone with an ESP32 and RGB LED mounted near the camera operator. The application remains the central brain: it reads the ATEM state once, maps that state to configured cameras, and pushes only the relevant status to each registered client.

```text
ATEM switcher -> ATEM Tally application -> WebSocket -> phone POC
											   \-----> ESP32 + RGB LED
```

The application is intentionally read-only. Companion, the ATEM panel, or the switcher operator controls the production; this software observes and distributes tally state.

## Requirements

- macOS or Windows with Python 3.10+
- ATEM connected by Ethernet to the computer running the application
- ATEM IP address configured and known

## Setup

### One-click launch

Python 3.10 or newer must already be installed. On first launch, an internet
connection is required while the launcher creates a private environment and
installs the backend dependencies.

- **Windows:** double-click `Start ATEM Tally.bat`.
- **macOS:** double-click `Start ATEM Tally.command`.

The browser opens after the server is ready. Keep the Terminal or Command Prompt
window open while using ATEM Tally; closing it stops the server.

Before startup, the launcher checks whether port `8001` is available. If ATEM
Tally is already running, it opens the existing instance. If another application
owns the port, the launcher reports its process name and PID when the operating
system provides them, then exits without stopping that process.

The macOS launcher does not need administrator permission. If an archive or
email attachment removed its executable permission, open Terminal in the
project folder and run this once:

```bash
chmod +x "Start ATEM Tally.command"
```

Then double-click the launcher normally. If macOS blocks a downloaded copy,
right-click it, choose **Open**, and confirm **Open** on the first launch.

### macOS

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
cp .env.example .env
```

Run the macOS server:

```bash
python -m uvicorn main:app --host 0.0.0.0 --port 8001
```

### Windows PowerShell

```powershell
cd backend
python -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Run the Windows server:

```powershell
python -m uvicorn main:app --host 0.0.0.0 --port 8001
```

Edit `backend/.env` and set the ATEM's actual IP address. Leave
`PUBLIC_BASE_URL` empty to detect the producer computer's active Wi-Fi address
automatically. Set it explicitly only when an override is required:

```env
ATEM_IP=192.168.10.240
PUBLIC_BASE_URL=
```

Keep the camera labels in input order. The starter configuration assumes Camera 1–5 correspond to ATEM input source IDs 1–5; verify this against your switcher's input mapping before relying on the labels.

For non-sequential ATEM source IDs, define the cameras explicitly. When
`CAMERAS_JSON` is set, it replaces `CAMERA_COUNT` and `CAMERA_LABELS`:

```env
CAMERAS_JSON=[{"source":1,"label":"Camera 1"},{"source":3,"label":"Camera 3"}]
```

Open `http://localhost:8001` (or `http://127.0.0.1:8001`) on the computer running the application. From a phone on the same Wi-Fi, open `http://COMPUTER-WIFI-IP:8001`.

## ESP32 Backend Protocol

ESP32 devices use a dedicated WebSocket endpoint and do not use phone pairing
tokens. Configure devices only in the untracked `backend/.env` file:

```env
ESP32_DEVICES_JSON=[{"device_id":"esp32-01","token":"REPLACE_WITH_SECRET","source":2}]
ESP32_HEARTBEAT_INTERVAL_SECONDS=5
ESP32_DEVICE_TIMEOUT_SECONDS=15
```

Connect to `/ws/device/{device_id}` with an
`Authorization: Bearer <device-token>` header. The server immediately sends a
versioned full tally message containing independent `program` and `preview`
booleans. Devices must send a version 1 heartbeat with an increasing positive
sequence number at the configured interval. The server acknowledges valid
heartbeats and disconnects a device after the configured timeout.

Do not expose the FastAPI port to the public internet or commit device tokens.

## Frontend Development

The frontend uses framework-free TypeScript. It does not use Angular, React, a bundler, or a browser runtime library. The compiled JavaScript in `frontend/dist` is committed so Node.js is not required to run the application.

When changing files in `frontend/src`, install the TypeScript compiler and rebuild the browser modules:

```bash
cd frontend
npm install
npm run check
npm run build
```

The browser entry points are:

- `/` — system home and current ATEM summary
- `/producer` — producer monitor, camera-specific operator setup, reusable viewer QR codes, and live phone session status
- `/devices` — ESP device connection and heartbeat monitor
- `/pair/{token}` — camera operator tally generated by the producer

Each camera source has one active operator pairing. Additional viewers reuse that
pairing's QR code and appear as separate browser sessions in the producer view.
Creating a new operator pairing replaces the token and invalidates every phone
using the previous QR code.

## Notes

- The app only reads switcher state. It does not issue CUT, AUTO, Preview, or Program commands.
- PyATEMMax documents macOS support and exposes `programInput[0].videoSource` and `previewInput[0].videoSource`.
- If the ATEM uses a different source numbering scheme, adjust `source_label()` and the camera list mapping in `backend/app/atem/mapping.py`.
- Keep the ATEM and Mac on a trusted local network. Do not expose this development server directly to the public internet.
