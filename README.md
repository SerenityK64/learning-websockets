# ATEM Tally

Read-only, responsive browser dashboard for the Blackmagic ATEM 1 M/E Production Studio 4K. It displays Program (on-air) and Preview sources for the first M/E bus.

## Requirements

- macOS with Python 3.10+
- ATEM connected by Ethernet to the same LAN as the Mac
- ATEM IP address configured and known

## Setup

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
```

Edit `backend/.env` and set the ATEM's actual IP address. Keep the camera labels in input order. The starter configuration assumes Camera 1–5 correspond to ATEM input source IDs 1–5; verify this against your switcher's input mapping before relying on the labels.

Run the server:

```bash
uvicorn main:app --host 0.0.0.0 --port 8000
```

Open `http://127.0.0.1:8000` on the Mac. To open it on a phone on the same Wi-Fi, find the Mac's LAN IP address (for example with `ipconfig getifaddr en0`) and visit `http://MAC-LAN-IP:8000`.

## Notes

- The app only reads switcher state. It does not issue CUT, AUTO, Preview, or Program commands.
- PyATEMMax documents macOS support and exposes `programInput[0].videoSource` and `previewInput[0].videoSource`.
- If the ATEM uses a different source numbering scheme, adjust `source_label()` and the camera list mapping in `backend/app/atem/mapping.py`.
- Keep the ATEM and Mac on a trusted local network. Do not expose this development server directly to the public internet.
