import { type DeviceStatus, parseDeviceMonitor } from "./contracts.js";
import { byId } from "./shared.js";

const monitorStatus = byId<HTMLSpanElement>("monitor-status");
const configuredCount = byId<HTMLElement>("configured-count");
const onlineCount = byId<HTMLElement>("online-count");
const attentionCount = byId<HTMLElement>("attention-count");
const deviceGrid = byId<HTMLElement>("device-grid");
const monitorMessage = byId<HTMLElement>("monitor-message");

function formatDuration(seconds: number | null): string {
  if (seconds === null) return "Never";
  if (seconds < 1) return "Just now";
  if (seconds < 60) return `${Math.floor(seconds)}s ago`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  return `${Math.floor(seconds / 3600)}h ago`;
}

function formatConnectedAt(timestamp: number | null): string {
  if (timestamp === null) return "Never connected";
  return new Date(timestamp * 1000).toLocaleString();
}

function deviceHealth(
  device: DeviceStatus,
  heartbeatInterval: number,
): "online" | "stale" | "offline" {
  if (!device.connected) return "offline";
  if (
    device.heartbeat_age_seconds !== null
    && device.heartbeat_age_seconds > heartbeatInterval * 2
  ) {
    return "stale";
  }
  return "online";
}

function detail(label: string, value: string): HTMLDivElement {
  const item = document.createElement("div");
  const term = document.createElement("dt");
  const description = document.createElement("dd");
  term.textContent = label;
  description.textContent = value;
  item.append(term, description);
  return item;
}

function renderDevice(
  device: DeviceStatus,
  heartbeatInterval: number,
): HTMLElement {
  const health = deviceHealth(device, heartbeatInterval);
  const card = document.createElement("article");
  card.className = "device-card";
  card.dataset.state = health;

  const head = document.createElement("div");
  head.className = "device-card-head";
  const identity = document.createElement("div");
  const label = document.createElement("span");
  label.className = "eyebrow";
  label.textContent = `Source ${device.source} · ${device.camera_label}`;
  const heading = document.createElement("h2");
  heading.textContent = device.device_id;
  identity.append(label, heading);

  const status = document.createElement("span");
  status.className = "status-pill";
  status.dataset.state = health === "online" ? "online" : "warning";
  status.textContent = health === "online" ? "Online" : health === "stale" ? "Heartbeat delayed" : "Offline";
  head.append(identity, status);

  const details = document.createElement("dl");
  details.className = "device-details";
  details.append(
    detail("Last heartbeat", formatDuration(device.heartbeat_age_seconds)),
    detail("Connected since", formatConnectedAt(device.connected_at)),
    detail("Remote address", device.remote_address ?? "Unavailable"),
    detail("Assigned source", `${device.source} · ${device.camera_label}`),
  );

  const refreshButton = document.createElement("button");
  refreshButton.className = "device-refresh";
  refreshButton.type = "button";
  refreshButton.textContent = "Check now";
  refreshButton.addEventListener("click", async () => {
    refreshButton.disabled = true;
    refreshButton.textContent = "Checking…";
    try {
      const response = await fetch("/api/devices", { cache: "no-store" });
      if (!response.ok) throw new Error("Device status is unavailable");
      const monitor = parseDeviceMonitor(await response.json() as unknown);
      const updatedDevice = monitor.devices.find(
        (candidate) => candidate.device_id === device.device_id,
      );
      if (!updatedDevice) throw new Error("Device is no longer configured");
      card.replaceWith(
        renderDevice(updatedDevice, monitor.heartbeat_interval_seconds),
      );
      monitorMessage.textContent = `${device.device_id} checked just now · Offline timeout ${monitor.timeout_seconds}s`;
    } catch (error) {
      refreshButton.disabled = false;
      refreshButton.textContent = "Check again";
      monitorMessage.textContent = error instanceof Error
        ? error.message
        : "Device status is unavailable";
    }
  });

  card.append(head, details, refreshButton);
  return card;
}

async function refresh(): Promise<void> {
  try {
    const response = await fetch("/api/devices", { cache: "no-store" });
    if (!response.ok) throw new Error("Device status is unavailable");
    const monitor = parseDeviceMonitor(await response.json() as unknown);
    const health = monitor.devices.map((device) =>
      deviceHealth(device, monitor.heartbeat_interval_seconds));
    const online = health.filter((status) => status === "online").length;
    const attention = monitor.devices.length - online;

    configuredCount.textContent = String(monitor.devices.length);
    onlineCount.textContent = String(online);
    attentionCount.textContent = String(attention);
    deviceGrid.replaceChildren(
      ...monitor.devices.map((device) =>
        renderDevice(device, monitor.heartbeat_interval_seconds)),
    );
    monitorStatus.textContent = attention === 0 ? "All devices healthy" : `${attention} need attention`;
    monitorStatus.dataset.state = attention === 0 ? "online" : "warning";
    monitorMessage.textContent = `Refreshing every 2 seconds · Offline timeout ${monitor.timeout_seconds}s`;
  } catch (error) {
    monitorStatus.textContent = "Monitor unavailable";
    monitorStatus.dataset.state = "warning";
    monitorMessage.textContent = error instanceof Error ? error.message : "Device status is unavailable";
  } finally {
    window.setTimeout(() => void refresh(), 2000);
  }
}

void refresh();
