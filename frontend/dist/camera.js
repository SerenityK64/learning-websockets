import { parseCameraMessage } from "./contracts.js";
import { byId, connectSocket } from "./shared.js";
const panel = byId("tally");
const cameraLabel = byId("camera-label");
const stateLabel = byId("state");
const operatorLabel = byId("operator");
const connection = byId("connection");
const message = byId("message");
const token = window.location.pathname.split("/").filter(Boolean).at(-1);
let pairingReplaced = false;
let heartbeatTimer;
let heartbeatSequence = 0;
function stopHeartbeat() {
    if (heartbeatTimer !== undefined) {
        window.clearInterval(heartbeatTimer);
        heartbeatTimer = undefined;
    }
}
function connect() {
    if (!token) {
        panel.dataset.state = "disconnected";
        stateLabel.textContent = "INVALID PAIRING";
        message.textContent = "Open this view by scanning a producer-generated QR code.";
        return;
    }
    const socket = connectSocket(`/ws/camera/${encodeURIComponent(token)}`, {
        parse: parseCameraMessage,
        onOpen: () => {
            connection.textContent = "Connected";
            connection.dataset.state = "online";
            const sendHeartbeat = () => {
                if (socket.readyState === WebSocket.OPEN) {
                    socket.send(JSON.stringify({
                        type: "heartbeat",
                        sequence: ++heartbeatSequence,
                    }));
                }
            };
            sendHeartbeat();
            heartbeatTimer = window.setInterval(sendHeartbeat, 5000);
        },
        onMessage: (data) => {
            if (data.event === "heartbeat_ack")
                return;
            pairingReplaced = data.event === "pairing_replaced";
            if (pairingReplaced) {
                panel.dataset.state = "disconnected";
                stateLabel.textContent = "PAIRING REPLACED";
                connection.textContent = "Replaced";
                connection.dataset.state = "warning";
                message.textContent = "This camera was paired to another device. Ask the producer for a new QR code.";
                return;
            }
            const status = data.connected ? data.status ?? "standby" : "disconnected";
            panel.dataset.state = status;
            stateLabel.textContent = {
                program: "ON AIR",
                preview: "PREVIEW",
                standby: "STANDBY",
                disconnected: "DISCONNECTED",
            }[status];
            cameraLabel.textContent = data.camera_label ?? "Camera";
            operatorLabel.textContent = data.operator_name ? `Operator · ${data.operator_name}` : "";
            connection.textContent = data.connected ? "Linked" : "Disconnected";
            connection.dataset.state = data.connected ? "online" : "warning";
            message.textContent = data.message ?? "Connected to the producer application.";
        },
        onClose: (event) => {
            stopHeartbeat();
            if (pairingReplaced)
                return;
            panel.dataset.state = "connecting";
            stateLabel.textContent = "CONNECTING";
            connection.textContent = `Retrying · ${event.code}`;
            connection.dataset.state = "warning";
            message.textContent = "Connection lost. Reconnecting to the producer application…";
            window.setTimeout(connect, 1500);
        },
    });
}
connect();
