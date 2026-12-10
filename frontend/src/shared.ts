export function byId<T extends HTMLElement>(id: string): T {
  const element = document.getElementById(id);
  if (!element) {
    throw new Error(`Missing required element: #${id}`);
  }
  return element as T;
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

export function socketUrl(path: string): string {
  const protocol = window.location.protocol === "https:" ? "wss" : "ws";
  return `${protocol}://${window.location.host}${path}`;
}

interface SocketHandlers<T> {
  parse: (value: unknown) => T;
  onMessage: (message: T) => void;
  onOpen?: () => void;
  onClose?: (event: CloseEvent) => void;
}

export function connectSocket<T>(
  path: string,
  handlers: SocketHandlers<T>,
): WebSocket {
  const socket = new WebSocket(socketUrl(path));
  socket.addEventListener("open", () => handlers.onOpen?.());
  socket.addEventListener("message", (event: MessageEvent<string>) => {
    try {
      handlers.onMessage(handlers.parse(JSON.parse(event.data) as unknown));
    } catch (error) {
      console.error("WebSocket message error", error, event.data);
    }
  });
  socket.addEventListener("close", (event) => handlers.onClose?.(event));
  socket.addEventListener("error", (error) => {
    console.error("WebSocket transport error", error);
  });
  return socket;
}