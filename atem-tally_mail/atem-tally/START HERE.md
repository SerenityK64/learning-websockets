# ATEM Tally — one-click launch

## Start the application

### macOS
1. Install Python 3.10 or newer if it is not already installed.
2. Extract this ZIP file.
3. Double-click **Start ATEM Tally.command**.
4. If macOS blocks it the first time, right-click the file, choose **Open**, then confirm **Open**.
5. The launcher prepares the Python environment and installs the required packages on first launch. This requires an internet connection. Later launches skip the installation.
6. Your browser opens at `http://localhost:8000`.

### Windows
1. Install Python 3.10 or newer and ensure the Python launcher (`py`) is available.
2. Extract this ZIP file.
3. Double-click **Start ATEM Tally.bat**.
4. Your browser opens at `http://localhost:8000`.

Keep the launcher window open while using the application. Closing it stops the backend.

## Open the application on phones or other computers

The computer running the launcher hosts the application. Other devices must be connected to the same Wi-Fi/LAN.

The launcher prints a network address such as `http://192.168.1.25:8000`. Open that address in the other device's browser. Do not use `localhost` on the other device.

If another device cannot connect:
- Allow Python incoming connections in the computer's firewall.
- Ensure both devices are on the same network and that Wi-Fi client isolation is disabled.
- The host computer must remain awake and connected.

## ATEM configuration

Edit `backend/.env` using a text editor before starting the app:
- `ATEM_IP`: the actual IP address of the ATEM switcher, reachable from the computer hosting this application.
- `CAMERAS_JSON`: map ATEM source IDs to the labels shown by the app.
- `PUBLIC_BASE_URL`: normally leave blank. The app uses the address through which the producer page was opened when generating pairing links.

The included `.env` preserves the supplied camera mapping and ATEM IP. Verify the ATEM IP on the target network before relying on live tally.

## What changed

- Added macOS and Windows double-click launchers.
- Added a bootstrap script that creates a project-local Python environment and installs backend dependencies on first launch.
- The backend already serves the compiled frontend from the same port, so a separate frontend server or Node.js installation is not needed to run the application.
- Removed the bundled virtual environment, Git internals, caches, and runtime logs from the distribution ZIP. The application source and compiled frontend are retained.

## Requirements / limitations

- Python 3.10+ must be installed on the target computer.
- Internet access is required on first launch to install Python dependencies.
- The launcher starts the web app locally and makes it reachable on the local network. It does not install a native macOS `.app` bundle and does not deploy the app to a public server.
- Do not expose port 8000 to the public internet.
