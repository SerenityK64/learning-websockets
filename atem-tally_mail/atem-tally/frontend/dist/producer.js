import { parseMonitorState, } from "./contracts.js";
import { byId, connectSocket, isRecord } from "./shared.js";
const cameraSelect = byId("camera");
const operatorInput = byId("operator");
const pairButton = byId("pair");
const qrResult = byId("qr-result");
const qr = byId("qr");
const pairUrl = byId("pair-url");
const connection = byId("connection");
const message = byId("message");
function parseCameraOptions(value) {
    if (!Array.isArray(value))
        throw new Error("Invalid camera list");
    return value.filter(isRecord).map((camera) => ({
        source: Number(camera.source),
        label: String(camera.label ?? "Camera"),
    }));
}
function parsePairing(value) {
    if (!isRecord(value) || typeof value.pair_url !== "string" || typeof value.qr_svg !== "string") {
        throw new Error("Invalid pairing response");
    }
    return { pair_url: value.pair_url, qr_svg: value.qr_svg };
}
async function loadCameras() {
    const response = await fetch("/api/cameras");
    if (!response.ok)
        throw new Error("Unable to load cameras");
    const cameras = parseCameraOptions(await response.json());
    cameraSelect.replaceChildren(...cameras.map((camera) => {
        const option = document.createElement("option");
        option.value = String(camera.source);
        option.textContent = `${camera.label} · Input ${camera.source}`;
        return option;
    }));
}
async function createPairing() {
    const operatorName = operatorInput.value.trim();
    if (!operatorName) {
        operatorInput.focus();
        return;
    }
    pairButton.disabled = true;
    pairButton.textContent = "Generating…";
    try {
        const response = await fetch("/api/pairings", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                source: Number(cameraSelect.value),
                operator_name: operatorName,
            }),
        });
        const body = await response.json();
        if (!response.ok) {
            const detail = isRecord(body) && typeof body.detail === "string" ? body.detail : "Unable to create pairing";
            throw new Error(detail);
        }
        const pairing = parsePairing(body);
        qr.innerHTML = pairing.qr_svg;
        pairUrl.href = pairing.pair_url;
        pairUrl.textContent = pairing.pair_url;
        qrResult.hidden = false;
    }
    catch (error) {
        pairUrl.removeAttribute("href");
        pairUrl.textContent = error instanceof Error ? error.message : "Unable to create pairing";
        qrResult.hidden = false;
    }
    finally {
        pairButton.disabled = false;
        pairButton.textContent = "Generate QR code";
    }
}
function connect() {
    connectSocket("/ws", {
        parse: parseMonitorState,
        onOpen: () => {
            connection.textContent = "Backend connected";
            connection.dataset.state = "online";
        },
        onMessage: (state) => {
            connection.textContent = state.connected ? "ATEM linked" : "ATEM unavailable";
            connection.dataset.state = state.connected ? "online" : "warning";
            byId("program").textContent = state.program_label ?? "Waiting for ATEM";
            byId("preview").textContent = state.preview_label ?? "—";
            message.textContent = state.message;
            const cameraGrid = byId("cameras");
            cameraGrid.replaceChildren(...state.cameras.map((camera) => {
                const item = document.createElement("article");
                item.className = `camera ${camera.on_air ? "onair" : camera.preview ? "preview" : ""}`;
                const label = document.createElement("strong");
                label.textContent = camera.label;
                const status = document.createElement("span");
                status.className = "tag";
                status.textContent = camera.on_air ? "ON AIR" : camera.preview ? "PREVIEW" : "STANDBY";
                item.append(label, status);
                return item;
            }));
        },
        onClose: (event) => {
            connection.textContent = `Reconnecting (${event.code})`;
            connection.dataset.state = "warning";
            message.textContent = `Backend WebSocket closed. Retrying…`;
            window.setTimeout(connect, 1500);
        },
    });
}
pairButton.addEventListener("click", () => void createPairing());
operatorInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter")
        void createPairing();
});
void loadCameras().catch((error) => {
    message.textContent = error instanceof Error ? error.message : "Unable to load cameras";
});
connect();
