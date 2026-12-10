import { parseMonitorState, parseNetworkStatus } from "./contracts.js";
import { byId, connectSocket } from "./shared.js";

const backendStatus = byId<HTMLSpanElement>("backend-status");
const atemStatus = byId<HTMLSpanElement>("atem-status");
const atemIp = byId<HTMLElement>("atem-ip");
const atemMessage = byId<HTMLElement>("atem-message");
const program = byId<HTMLElement>("program");
const preview = byId<HTMLElement>("preview");
const wifiStatus = byId<HTMLSpanElement>("wifi-status");
const wifiName = byId<HTMLElement>("wifi-name");
const wifiInterface = byId<HTMLElement>("wifi-interface");
const wifiSignal = byId<HTMLElement>("wifi-signal");
const wifiSignalBar = byId<HTMLElement>("wifi-signal-bar");
const appIp = byId<HTMLElement>("app-ip");
const appUrl = byId<HTMLAnchorElement>("app-url");
const mobileInstruction = byId<HTMLElement>("mobile-instruction");

function signalDescription(signal: number): string {
  if (signal >= 75) return "Strong";
  if (signal >= 50) return "Fair";
  return "Weak";
}

async function refreshNetwork(): Promise<void> {
  try {
    const response = await fetch("/api/network", { cache: "no-store" });
    if (!response.ok) throw new Error("Network status unavailable");
    const network = parseNetworkStatus(await response.json() as unknown);
    const ssid = network.wifi_ssid ?? "Unavailable";
    const signal = network.wifi_signal_percent;
    wifiName.textContent = ssid;
    wifiInterface.textContent = network.wifi_interface ?? "Unavailable";
    wifiSignal.textContent = signal === null ? "Unavailable" : `${signal}% · ${signalDescription(signal)}`;
    wifiSignalBar.style.width = `${signal ?? 0}%`;
    wifiSignalBar.parentElement?.setAttribute("aria-valuenow", String(signal ?? 0));
    appIp.textContent = network.app_ip ?? "Unavailable";
    appUrl.href = network.app_url;
    appUrl.textContent = network.app_url;
    wifiStatus.textContent = network.wifi_ssid ? "Wi-Fi detected" : "Wi-Fi unavailable";
    wifiStatus.dataset.state = network.wifi_ssid ? "online" : "warning";
    mobileInstruction.textContent = network.wifi_ssid
      ? `Camera phones must join “${network.wifi_ssid}” and open the address above.`
      : "Connect camera phones to the same Wi-Fi network as this computer, then open the address above.";
  } catch (error) {
    wifiStatus.textContent = "Network check failed";
    wifiStatus.dataset.state = "warning";
    mobileInstruction.textContent = error instanceof Error ? error.message : "Network status unavailable";
  } finally {
    window.setTimeout(() => void refreshNetwork(), 15000);
  }
}

function connect(): void {
  connectSocket("/ws", {
    parse: parseMonitorState,
    onOpen: () => {
      backendStatus.textContent = "Backend connected";
      backendStatus.dataset.state = "online";
    },
    onMessage: (state) => {
      const switcherIp = state.switcher_ip ?? "not configured";
      atemStatus.textContent = state.connected ? `ATEM connected at ${switcherIp}` : `ATEM unavailable at ${switcherIp}`;
      atemStatus.dataset.state = state.connected ? "online" : "warning";
      atemIp.textContent = switcherIp;
      atemMessage.textContent = state.message;
      program.textContent = state.program_label ?? "Waiting";
      preview.textContent = state.preview_label ?? "Waiting";
    },
    onClose: () => {
      backendStatus.textContent = "Backend reconnecting";
      backendStatus.dataset.state = "warning";
      atemStatus.textContent = "ATEM status unavailable";
      atemStatus.dataset.state = "warning";
      window.setTimeout(connect, 1500);
    },
  });
}

void refreshNetwork();
connect();