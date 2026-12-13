import { isRecord } from "./shared.js";
function nullableString(value) {
    return typeof value === "string" ? value : null;
}
export function parseMonitorState(value) {
    if (!isRecord(value) || typeof value.connected !== "boolean") {
        throw new Error("Invalid monitor state");
    }
    const cameras = Array.isArray(value.cameras)
        ? value.cameras.filter(isRecord).map((camera) => ({
            source: Number(camera.source),
            label: String(camera.label ?? "Camera"),
            on_air: camera.on_air === true,
            preview: camera.preview === true,
        }))
        : [];
    return {
        connected: value.connected,
        switcher_ip: nullableString(value.switcher_ip),
        program_label: nullableString(value.program_label),
        preview_label: nullableString(value.preview_label),
        cameras,
        message: typeof value.message === "string" ? value.message : "",
    };
}
export function parseCameraMessage(value) {
    if (!isRecord(value)) {
        throw new Error("Invalid camera message");
    }
    if (value.event === "pairing_replaced") {
        return { event: "pairing_replaced" };
    }
    if (value.event === "heartbeat_ack" && typeof value.sequence === "number") {
        return { event: "heartbeat_ack", sequence: value.sequence };
    }
    const status = value.status;
    if (status !== "program" && status !== "preview" && status !== "standby") {
        throw new Error("Invalid camera status");
    }
    return {
        operator_name: typeof value.operator_name === "string" ? value.operator_name : undefined,
        camera_label: typeof value.camera_label === "string" ? value.camera_label : undefined,
        connected: value.connected === true,
        status,
        message: typeof value.message === "string" ? value.message : undefined,
    };
}
export function parsePairingResponse(value) {
    if (!isRecord(value)
        || typeof value.source !== "number"
        || typeof value.camera_label !== "string"
        || typeof value.operator_name !== "string"
        || typeof value.pair_url !== "string"
        || typeof value.qr_svg !== "string") {
        throw new Error("Invalid pairing response");
    }
    return {
        source: value.source,
        camera_label: value.camera_label,
        operator_name: value.operator_name,
        pair_url: value.pair_url,
        qr_svg: value.qr_svg,
    };
}
export function parsePairingStatuses(value) {
    if (!Array.isArray(value)) {
        throw new Error("Invalid pairing status list");
    }
    return value.map((pairing) => {
        if (!isRecord(pairing)
            || typeof pairing.source !== "number"
            || typeof pairing.camera_label !== "string"
            || typeof pairing.operator_name !== "string"
            || typeof pairing.token_hint !== "string"
            || typeof pairing.created_at !== "number"
            || !Array.isArray(pairing.sessions)) {
            throw new Error("Invalid pairing status");
        }
        return {
            source: pairing.source,
            camera_label: pairing.camera_label,
            operator_name: pairing.operator_name,
            token_hint: pairing.token_hint,
            created_at: pairing.created_at,
            sessions: pairing.sessions.map((session) => {
                if (!isRecord(session)
                    || typeof session.connection_id !== "string"
                    || typeof session.connected_at !== "number"
                    || typeof session.heartbeat_age_seconds !== "number"
                    || typeof session.connected !== "boolean") {
                    throw new Error("Invalid operator session");
                }
                return {
                    connection_id: session.connection_id,
                    remote_address: nullableString(session.remote_address),
                    connected_at: session.connected_at,
                    heartbeat_age_seconds: session.heartbeat_age_seconds,
                    connected: session.connected,
                    disconnected_at: typeof session.disconnected_at === "number"
                        ? session.disconnected_at
                        : null,
                };
            }),
        };
    });
}
export function parseNetworkStatus(value) {
    if (!isRecord(value) || typeof value.app_url !== "string") {
        throw new Error("Invalid network status");
    }
    return {
        wifi_ssid: nullableString(value.wifi_ssid),
        wifi_signal_percent: typeof value.wifi_signal_percent === "number" ? value.wifi_signal_percent : null,
        wifi_interface: nullableString(value.wifi_interface),
        app_url: value.app_url,
        app_ip: nullableString(value.app_ip),
    };
}
export function parseDeviceMonitor(value) {
    if (!isRecord(value)
        || typeof value.heartbeat_interval_seconds !== "number"
        || typeof value.timeout_seconds !== "number"
        || !Array.isArray(value.devices)) {
        throw new Error("Invalid device monitor response");
    }
    const devices = value.devices.map((device) => {
        if (!isRecord(device)
            || typeof device.device_id !== "string"
            || typeof device.source !== "number"
            || typeof device.camera_label !== "string"
            || typeof device.connected !== "boolean") {
            throw new Error("Invalid device status");
        }
        return {
            device_id: device.device_id,
            source: device.source,
            camera_label: device.camera_label,
            connected: device.connected,
            heartbeat_age_seconds: typeof device.heartbeat_age_seconds === "number"
                ? device.heartbeat_age_seconds
                : null,
            connected_at: typeof device.connected_at === "number"
                ? device.connected_at
                : null,
            remote_address: nullableString(device.remote_address),
        };
    });
    return {
        heartbeat_interval_seconds: value.heartbeat_interval_seconds,
        timeout_seconds: value.timeout_seconds,
        devices,
    };
}
