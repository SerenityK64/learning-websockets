export function byId(id) {
    const element = document.getElementById(id);
    if (!element) {
        throw new Error(`Missing required element: #${id}`);
    }
    return element;
}
export function isRecord(value) {
    return typeof value === "object" && value !== null;
}
export function socketUrl(path) {
    const protocol = window.location.protocol === "https:" ? "wss" : "ws";
    return `${protocol}://${window.location.host}${path}`;
}
export function connectSocket(path, handlers) {
    const socket = new WebSocket(socketUrl(path));
    socket.addEventListener("open", () => handlers.onOpen?.());
    socket.addEventListener("message", (event) => {
        try {
            handlers.onMessage(handlers.parse(JSON.parse(event.data)));
        }
        catch (error) {
            console.error("WebSocket message error", error, event.data);
        }
    });
    socket.addEventListener("close", (event) => handlers.onClose?.(event));
    socket.addEventListener("error", (error) => {
        console.error("WebSocket transport error", error);
    });
    return socket;
}
