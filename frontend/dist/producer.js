import { parseMonitorState, parsePairingResponse, parsePairingStatuses, } from "./contracts.js";
import { byId, connectSocket, isRecord } from "./shared.js";
const connection = byId("connection");
const message = byId("message");
const cameraGrid = byId("cameras");
const pairingList = byId("pairing-list");
const pairingMessage = byId("pairing-message");
const qrResult = byId("qr-result");
const qrTitle = byId("qr-title");
const qr = byId("qr");
const pairUrl = byId("pair-url");
let pairingFingerprint = "";
const cameraElements = new Map();
function errorDetail(value, fallback) {
    return isRecord(value) && typeof value.detail === "string"
        ? value.detail
        : fallback;
}
function showQr(pairing) {
    qrTitle.textContent = `${pairing.camera_label} · ${pairing.operator_name}`;
    qr.innerHTML = pairing.qr_svg;
    pairUrl.href = pairing.pair_url;
    pairUrl.textContent = pairing.pair_url;
    qrResult.hidden = false;
    qrResult.scrollIntoView({ behavior: "smooth", block: "nearest" });
}
async function createPairing(source, input, button) {
    const operatorName = input.value.trim();
    if (!operatorName) {
        input.focus();
        return;
    }
    button.disabled = true;
    button.textContent = "Generating…";
    try {
        const response = await fetch("/api/pairings", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ source, operator_name: operatorName }),
        });
        const body = await response.json();
        if (!response.ok) {
            throw new Error(errorDetail(body, "Unable to create pairing"));
        }
        showQr(parsePairingResponse(body));
        await refreshPairings();
    }
    catch (error) {
        pairingMessage.textContent = error instanceof Error
            ? error.message
            : "Unable to create pairing";
    }
    finally {
        button.disabled = false;
        button.textContent = "Generate new operator QR";
    }
}
function createCameraCard(camera) {
    const card = document.createElement("details");
    card.className = "camera camera-setup-card";
    const summary = document.createElement("summary");
    const identity = document.createElement("div");
    const label = document.createElement("strong");
    label.textContent = camera.label;
    const source = document.createElement("span");
    source.className = "eyebrow";
    source.textContent = `Source ${camera.source}`;
    identity.append(label, source);
    const status = document.createElement("span");
    status.className = "tag";
    summary.append(identity, status);
    const setup = document.createElement("div");
    setup.className = "camera-setup";
    const helper = document.createElement("p");
    helper.className = "helper";
    helper.textContent = "Enter the primary operator name. Generating a new QR replaces any current pairing for this source.";
    const field = document.createElement("label");
    field.className = "field";
    const fieldLabel = document.createElement("span");
    fieldLabel.textContent = "Operator name";
    const input = document.createElement("input");
    input.maxLength = 60;
    input.placeholder = "e.g. Firefly";
    input.autocomplete = "off";
    field.append(fieldLabel, input);
    const button = document.createElement("button");
    button.className = "primary";
    button.type = "button";
    button.textContent = "Generate new operator QR";
    button.addEventListener("click", () => void createPairing(camera.source, input, button));
    input.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
            event.preventDefault();
            void createPairing(camera.source, input, button);
        }
    });
    setup.append(helper, field, button);
    card.append(summary, setup);
    return { card, status, input, button };
}
function renderCameras(cameras) {
    const configuredSources = new Set(cameras.map((camera) => camera.source));
    for (const [source, elements] of cameraElements) {
        if (!configuredSources.has(source)) {
            elements.card.remove();
            cameraElements.delete(source);
        }
    }
    for (const camera of cameras) {
        let elements = cameraElements.get(camera.source);
        if (!elements) {
            elements = createCameraCard(camera);
            cameraElements.set(camera.source, elements);
            cameraGrid.append(elements.card);
        }
        elements.card.classList.toggle("onair", camera.on_air);
        elements.card.classList.toggle("preview", !camera.on_air && camera.preview);
        elements.status.textContent = camera.on_air
            ? "ON AIR"
            : camera.preview
                ? "PREVIEW"
                : "STANDBY";
    }
}
function formatTime(timestamp) {
    return new Date(timestamp * 1000).toLocaleString();
}
function sessionState(session) {
    if (!session.connected)
        return "Disconnected";
    return session.heartbeat_age_seconds > 10 ? "Heartbeat delayed" : "Connected";
}
async function showExistingQr(source) {
    const response = await fetch(`/api/pairings/${source}`, { cache: "no-store" });
    const body = await response.json();
    if (!response.ok) {
        throw new Error(errorDetail(body, "Unable to load pairing"));
    }
    showQr(parsePairingResponse(body));
}
function openOperatorSetup(source, operatorName) {
    const camera = cameraElements.get(source);
    if (!camera)
        return;
    camera.card.open = true;
    camera.input.value = operatorName;
    camera.input.focus();
    camera.card.scrollIntoView({ behavior: "smooth", block: "center" });
}
function renderPairing(pairing, wasOpen) {
    const details = document.createElement("details");
    details.className = "pairing-entry";
    details.open = wasOpen;
    details.dataset.source = String(pairing.source);
    const summary = document.createElement("summary");
    const identity = document.createElement("div");
    const camera = document.createElement("strong");
    camera.textContent = pairing.camera_label;
    const operator = document.createElement("span");
    operator.textContent = `${pairing.operator_name} · ${pairing.token_hint}`;
    identity.append(camera, operator);
    const connected = pairing.sessions.filter((session) => session.connected).length;
    const count = document.createElement("span");
    count.className = "status-pill";
    count.dataset.state = connected > 0 ? "online" : "warning";
    count.textContent = `${connected} viewer${connected === 1 ? "" : "s"}`;
    summary.append(identity, count);
    const body = document.createElement("div");
    body.className = "pairing-entry-body";
    const metadata = document.createElement("dl");
    metadata.className = "pairing-metadata";
    metadata.append(detail("Pairing token", pairing.token_hint), detail("Camera source", `${pairing.source} · ${pairing.camera_label}`), detail("Operator name", pairing.operator_name), detail("Pairing created", formatTime(pairing.created_at)));
    const actions = document.createElement("div");
    actions.className = "pairing-actions";
    const viewerButton = document.createElement("button");
    viewerButton.type = "button";
    viewerButton.textContent = "Add viewer";
    viewerButton.addEventListener("click", () => {
        void showExistingQr(pairing.source).catch((error) => {
            pairingMessage.textContent = error instanceof Error
                ? error.message
                : "Unable to load pairing";
        });
    });
    const operatorButton = document.createElement("button");
    operatorButton.type = "button";
    operatorButton.textContent = "New operator";
    operatorButton.addEventListener("click", () => openOperatorSetup(pairing.source, ""));
    actions.append(viewerButton, operatorButton);
    const sessions = document.createElement("div");
    sessions.className = "session-tree";
    if (pairing.sessions.length === 0) {
        const empty = document.createElement("p");
        empty.className = "helper";
        empty.textContent = "No phone has opened this pairing yet.";
        sessions.append(empty);
    }
    else {
        pairing.sessions.forEach((session, index) => {
            const sessionDetails = document.createElement("details");
            sessionDetails.className = "session-entry";
            sessionDetails.dataset.connectionId = session.connection_id;
            const sessionSummary = document.createElement("summary");
            const sessionName = document.createElement("strong");
            sessionName.textContent = `Viewer ${index + 1}`;
            const status = document.createElement("span");
            status.className = "session-status";
            status.textContent = sessionState(session);
            sessionSummary.append(sessionName, status);
            const list = document.createElement("dl");
            const heartbeatDetail = detail("Last browser heartbeat", `${Math.floor(session.heartbeat_age_seconds)}s ago`);
            heartbeatDetail.querySelector("dd")?.classList.add("heartbeat-age");
            list.append(detail("Connection ID", session.connection_id), detail("Remote address", session.remote_address ?? "Unavailable"), detail("Connection time", formatTime(session.connected_at)), heartbeatDetail, detail("Connection status", sessionState(session)));
            list.lastElementChild
                ?.querySelector("dd")
                ?.classList.add("session-status-detail");
            sessionDetails.append(sessionSummary, list);
            sessions.append(sessionDetails);
        });
    }
    body.append(metadata, actions, sessions);
    details.append(summary, body);
    return details;
}
function detail(label, value) {
    const item = document.createElement("div");
    const term = document.createElement("dt");
    const description = document.createElement("dd");
    term.textContent = label;
    description.textContent = value;
    item.append(term, description);
    return item;
}
function pairingStructure(pairings) {
    return JSON.stringify(pairings.map((pairing) => ({
        source: pairing.source,
        operator_name: pairing.operator_name,
        token_hint: pairing.token_hint,
        created_at: pairing.created_at,
        sessions: pairing.sessions.map((session) => ({
            connection_id: session.connection_id,
            remote_address: session.remote_address,
            connected_at: session.connected_at,
            connected: session.connected,
            disconnected_at: session.disconnected_at,
        })),
    })));
}
function updateHeartbeatAges(pairings) {
    for (const pairing of pairings) {
        for (const session of pairing.sessions) {
            const entry = pairingList.querySelector(`.session-entry[data-connection-id="${CSS.escape(session.connection_id)}"]`);
            const heartbeat = entry?.querySelector(".heartbeat-age");
            const status = entry?.querySelector(".session-status");
            const statusDetail = entry?.querySelector(".session-status-detail");
            if (heartbeat) {
                heartbeat.textContent = `${Math.floor(session.heartbeat_age_seconds)}s ago`;
            }
            if (status) {
                status.textContent = sessionState(session);
            }
            if (statusDetail) {
                statusDetail.textContent = sessionState(session);
            }
        }
    }
}
async function refreshPairings() {
    const openSources = new Set(Array.from(pairingList.querySelectorAll(".pairing-entry[open]")).map((entry) => Number(entry.dataset.source)));
    try {
        const response = await fetch("/api/pairings", { cache: "no-store" });
        if (!response.ok)
            throw new Error("Unable to load operator pairings");
        const pairings = parsePairingStatuses(await response.json());
        const nextFingerprint = pairingStructure(pairings);
        if (nextFingerprint !== pairingFingerprint) {
            pairingList.replaceChildren(...pairings.map((pairing) => renderPairing(pairing, openSources.has(pairing.source))));
            pairingFingerprint = nextFingerprint;
        }
        else {
            updateHeartbeatAges(pairings);
        }
        pairingMessage.textContent = pairings.length === 0
            ? "Expand a camera above to create the first operator pairing."
            : "Add viewer reuses the current QR. New operator replaces it.";
    }
    catch (error) {
        pairingMessage.textContent = error instanceof Error
            ? error.message
            : "Unable to load operator pairings";
    }
    finally {
        window.setTimeout(() => void refreshPairings(), 2000);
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
            connection.textContent = state.connected
                ? "ATEM linked"
                : "ATEM unavailable";
            connection.dataset.state = state.connected ? "online" : "warning";
            byId("program").textContent =
                state.program_label ?? "Waiting for ATEM";
            byId("preview").textContent =
                state.preview_label ?? "—";
            message.textContent = state.message;
            renderCameras(state.cameras);
        },
        onClose: (event) => {
            connection.textContent = `Reconnecting (${event.code})`;
            connection.dataset.state = "warning";
            message.textContent = "Backend WebSocket closed. Retrying…";
            window.setTimeout(connect, 1500);
        },
    });
}
void refreshPairings();
connect();
