# Second Audit - ESP32 Implementation Verification

Audit date: December 11, 2026

**Scope:** Current source only. No project files were modified during the audit itself.

## 1. ATEM Client

Source: [`backend/app/atem/client.py`](./backend/app/atem/client.py)

### Initialization

```python
class ATEMClient:
    def __init__(self, settings: Settings, state: MonitorStateStore) -> None:
        self.settings = settings
        self.state = state
        self.switcher: Any = None
```

The client retains configuration, the shared state store, and eventually a PyATEMMax instance. There is no lifecycle lock or explicit client status.

### Connection and monitoring loop

`ATEMClient.run`:

```python
def run(self, stop_event: threading.Event) -> None:
    if not self.settings.atem_ip:
        self.state.update({"message": "ATEM_IP is missing."})
        logger.error("ATEM_IP is missing; ATEM monitor will not start")
        return

    try:
        self.switcher = PyATEMMax.ATEMMax()
        log_level = getattr(logging, self.settings.log_level, logging.INFO)
        self.switcher.setLogLevel(log_level)
        self.switcher.setSocketLogLevel(log_level)
        logger.info("Connecting to ATEM at %s", self.settings.atem_ip)
        self.switcher.connect(self.settings.atem_ip)

        while not stop_event.is_set():
            self._read_state()
            time.sleep(0.25)
    except Exception:
        self.state.update({
            "connected": False,
            "message": "ATEM connection failed; check the logs.",
        })
        logger.exception("ATEM connection error")
```

There is no separate application-level connection method. `run()` directly calls `switcher.connect()`.

Important details:

- PyATEMMax connection is asynchronous.
- The loop polls every 250 ms.
- `time.sleep(0.25)` can delay shutdown by up to 250 ms.
- A top-level exception permanently ends the monitor thread.
- There is no `finally` block.
- `switcher.disconnect()` is never called.

### State reading

`ATEMClient._read_state`:

```python
def _read_state(self) -> None:
    connected = bool(getattr(self.switcher, "connected", False))
    self.state.update({
        "connected": connected,
        "switcher_ip": self.settings.atem_ip,
    })

    if not connected:
        self.state.update({
            "message": "Waiting for ATEM connection / initial state snapshot..."
        })
        return

    try:
        program = self.switcher.programInput[0].videoSource
        preview = self.switcher.previewInput[0].videoSource
        program_value = int(program.value)
        preview_value = int(preview.value)
        self.state.update({
            "program_source": program_value,
            "preview_source": preview_value,
            "program_label": source_label(program_value, self.settings),
            "preview_label": source_label(preview_value, self.settings),
            "cameras": camera_status(
                program_value,
                preview_value,
                self.settings,
            ),
            "message": "Connected. Monitoring Program and Preview.",
        })
    except Exception:
        self.state.update({
            "message": "Connected, but could not read switcher state; check the logs."
        })
        logger.exception("Failed to read ATEM switcher state")
```

### Program and Preview reading

- Program: `programInput[0].videoSource`
- Preview: `previewInput[0].videoSource`
- `[0]` selects M/E 1.
- `.value` correctly extracts the integer from PyATEMMax `ATEMConstant`.

### Current stale-state problem

When disconnected, only these fields change:

```python
connected = False
message = "Waiting..."
```

These remain unchanged:

- `program_source`
- `preview_source`
- `program_label`
- `preview_label`
- `cameras`

Read exceptions also preserve the previous tally.

### Safe stale-state clearing

Perform one store update containing the entire fail-safe state:

```text
connected = false
program_source = null
preview_source = null
program_label = null
preview_label = null
cameras = configured cameras with both flags false
message = appropriate error
```

Keeping all configured camera entries but clearing their flags preserves the producer layout. Returning an empty camera list would make camera cards disappear.

A `tally_valid` boolean is recommended:

- `connected`: ATEM transport connection.
- `tally_valid`: current Program/Preview values are trustworthy.

On read failure:

```text
connected = true
tally_valid = false
program = false
preview = false
```

The ESP32 can then show its fault/disconnected pattern rather than treating this as ordinary OFF.

### Shutdown recommendation

`run()` should use:

- `stop_event.wait(0.25)` instead of `time.sleep(0.25)`.
- A `finally` block.
- `self.switcher.disconnect()` in that `finally`.

PyATEMMax's `disconnect()` joins its communication/event threads and resets internal state, so it should run inside the monitor thread rather than concurrently from FastAPI.

## 2. Camera Mapping

Source: [`backend/app/atem/mapping.py`](./backend/app/atem/mapping.py)

### Current complete implementation

```python
def source_label(source: Any, settings: Settings) -> str:
    try:
        source_number = int(source)
    except (TypeError, ValueError):
        return f"Source {source}"
    if 1 <= source_number <= settings.camera_count:
        return settings.camera_labels[source_number - 1]
    return f"Source {source_number}"


def camera_status(
    program_source: int,
    preview_source: int,
    settings: Settings,
) -> list[CameraStatus]:
    return [
        CameraStatus(
            source=source,
            label=settings.camera_labels[source - 1],
            on_air=program_source == source,
            preview=preview_source == source,
        )
        for source in range(1, settings.camera_count + 1)
    ]
```

### Current assignment behavior

Source IDs are generated as:

```python
range(1, settings.camera_count + 1)
```

Therefore, with six cameras, the assumed ATEM IDs are exactly:

```text
1, 2, 3, 4, 5, 6
```

Labels are configurable, but physical source IDs are not independently configurable.

### Flag calculation

For each source:

```python
on_air = program_source == source
preview = preview_source == source
```

These flags are correctly independent and can both be true.

### Recommended mapping structure

Replace the parallel count/label configuration with typed camera definitions equivalent to:

```text
CameraDefinition
- source: int
- label: str
```

Configuration concept:

```json
[
  {"source": 1, "label": "ProPresenter"},
  {"source": 3, "label": "Center"},
  {"source": 5, "label": "Stage Left"}
]
```

Internally maintain:

```text
cameras_by_source: dict[int, CameraDefinition]
```

Benefits:

- Sparse or reordered ATEM source IDs work.
- Changing physical inputs requires configuration only.
- Tally calculations remain simple comparisons.
- Pairing and device assignment can validate against the same mapping.
- No indexing through `source - 1`.

Legacy `CAMERA_COUNT` and `CAMERA_LABELS` can remain temporarily as a fallback to avoid breaking the current environment.

## 3. State Management

### Current models

Source: [`backend/app/models.py`](./backend/app/models.py)

```python
class CameraStatus(BaseModel):
    source: int = Field(ge=1)
    label: str
    on_air: bool
    preview: bool


class MonitorState(BaseModel):
    connected: bool = False
    switcher_ip: str | None = None
    program_source: int | None = None
    preview_source: int | None = None
    program_label: str | None = None
    preview_label: str | None = None
    cameras: list[CameraStatus] = Field(default_factory=list)
    message: str
```

### Current state store

Source: [`backend/app/state.py`](./backend/app/state.py)

```python
class MonitorStateStore:
    def __init__(self, switcher_ip: str | None) -> None:
        self._lock = threading.RLock()
        self._data = MonitorState(
            connected=False,
            switcher_ip=switcher_ip,
            message="Set ATEM_IP in backend/.env, then restart the server.",
        )

    def update(self, values: dict[str, Any]) -> None:
        with self._lock:
            self._data = MonitorState.model_validate({
                **self._data.model_dump(),
                **values,
            })

    def snapshot(self) -> MonitorState:
        with self._lock:
            return self._data.model_copy(deep=True)
```

### Locking and atomicity

Each individual `update()` is atomic:

1. Acquire the `RLock`.
2. Copy the old model to a dictionary.
3. Merge new values.
4. Validate the complete resulting model.
5. Replace `_data`.
6. Release the lock.

Each `snapshot()` is also atomic and returns a deep copy.

However, `_read_state()` currently performs separate updates:

1. Update `connected`.
2. Later update Program/Preview/cameras.

A client can observe the intermediate state. Disconnect clearing should therefore happen in one update.

The ATEM library's Program and Preview reads are not protected by this lock; the lock only protects application state after those values have been read.

### Pairing state

`PairingStore` is another locked in-memory dictionary:

```python
self._pairings: dict[int, tuple[str, str]] = {}
```

It maps:

```text
camera source -> (pairing token, operator name)
```

It is unrelated to physical devices.

### Device registry integration

Add a separate `DeviceRegistry`; do not combine it with `MonitorStateStore`.

Recommended fields:

```text
device_id
assigned_source
connected
last_seen_monotonic
connected_at
connection_id
remote_address
```

Do not store or expose the authentication token in `DeviceStatus`.

Keeping this separate means:

- `/ws` can continue sending the existing `MonitorState`.
- Existing browser parsers remain compatible.
- Device lifecycle updates do not cause tally-state coupling.
- A future `/api/devices` endpoint can expose sanitized device status.
- Multiple devices can map to the same or different cameras.

`connection_id` is important: when a device reconnects before the old socket cleans up, cleanup from the old socket must not mark the new connection disconnected.

## 4. WebSocket and Pairing Implementation

Source: [`backend/app/routes.py`](./backend/app/routes.py)

### Pairing model

```python
class PairingRequest(BaseModel):
    source: int = Field(ge=1)
    operator_name: str = Field(min_length=1, max_length=60)
```

### Pairing page

```python
@app.get("/pair/{token}")
async def pairing_page(token: str):
    if pairings.find(token) is None:
        raise HTTPException(status_code=404, detail="This pairing is no longer active.")
    return FileResponse(FRONTEND_DIR / "camera.html")
```

### Pairing creation

```python
@app.post("/api/pairings")
async def create_pairing(request: Request, pairing: PairingRequest):
    if pairing.source > settings.camera_count:
        raise HTTPException(status_code=400, detail="Unknown camera source.")
    operator_name = pairing.operator_name.strip()
    if not operator_name:
        raise HTTPException(status_code=400, detail="Operator name is required.")

    token = pairings.create(pairing.source, operator_name)
    base_url = settings.public_base_url or str(request.base_url).rstrip("/")
    pair_url = base_url + f"/pair/{token}"
    qr = qrcode.make(pair_url, image_factory=SvgPathImage)
    output = BytesIO()
    qr.save(output)
    return {
        "source": pairing.source,
        "camera_label": settings.camera_labels[pairing.source - 1],
        "operator_name": operator_name,
        "pair_url": pair_url,
        "qr_svg": output.getvalue().decode("utf-8"),
    }
```

### Camera list

```python
@app.get("/api/cameras")
async def get_cameras():
    return [
        {"source": source, "label": settings.camera_labels[source - 1]}
        for source in range(1, settings.camera_count + 1)
    ]
```

These two routes also depend on sequential IDs and `source - 1` indexing.

### Producer WebSocket

```python
@app.websocket("/ws")
async def websocket_status(websocket: WebSocket):
    await websocket.accept()
    logger.info("Producer WebSocket connected: %s", websocket.client)
    try:
        while True:
            await websocket.send_json(state.snapshot().model_dump(mode="json"))
            await asyncio.sleep(0.25)
    except WebSocketDisconnect:
        logger.info("Producer WebSocket disconnected: %s", websocket.client)
    except Exception:
        logger.exception("Producer WebSocket failed: %s", websocket.client)
```

It sends a complete initial snapshot immediately and then sends unchanged snapshots four times per second.

### Camera WebSocket

```python
@app.websocket("/ws/camera/{token}")
async def websocket_camera(websocket: WebSocket, token: str):
    pairing = pairings.find(token)
    if pairing is None:
        await websocket.close(code=1008, reason="Pairing is no longer active")
        return

    source, operator_name = pairing
    await websocket.accept()
    logger.info(
        "Camera WebSocket connected: source=%s client=%s",
        source,
        websocket.client,
    )
    try:
        while True:
            current = pairings.find(token)
            if current is None or current[0] != source:
                await websocket.send_json({"event": "pairing_replaced"})
                await websocket.close(code=1008, reason="Pairing was replaced")
                return

            snapshot = state.snapshot()
            camera = next(
                (camera for camera in snapshot.cameras if camera.source == source),
                None,
            )
            await websocket.send_json({
                "operator_name": operator_name,
                "camera_label": settings.camera_labels[source - 1],
                "connected": snapshot.connected,
                "status": (
                    "program" if camera and camera.on_air
                    else "preview" if camera and camera.preview
                    else "standby"
                ),
                "message": snapshot.message,
            })
            await asyncio.sleep(0.25)
    except WebSocketDisconnect:
        logger.info(
            "Camera WebSocket disconnected: source=%s client=%s",
            source,
            websocket.client,
        )
    except Exception:
        logger.exception(
            "Camera WebSocket failed: source=%s client=%s",
            source,
            websocket.client,
        )
```

### Adding `/ws/device/{device_id}`

Add a separate endpoint; do not modify the semantics of `/ws` or `/ws/camera/{token}`.

Proposed sequence:

1. Read `device_id` from the path.
2. Look up configured device registration.
3. Read the bearer token from the WebSocket request headers.
4. Compare tokens using `secrets.compare_digest`.
5. Reject unknown or invalid devices before `accept()`.
6. Accept the socket.
7. Register a unique `connection_id`.
8. Resolve the assigned source from server configuration.
9. Send initial tally immediately.
10. Process heartbeats and changed tally states.
11. In `finally`, unregister only if that connection is still current.

The ESP32 must never choose its source by sending a source number. Assignment must remain server-controlled.

### Authentication options

| Option | Assessment |
|---|---|
| `Authorization: Bearer` header | Recommended; avoids token in URLs/logs |
| Query-string token | Easy, but likely to leak through logs/history |
| First WebSocket JSON message | Portable, but connection is accepted before authentication |
| Phone pairing token | Rejected; volatile and designed for a different client |
| Device ID only | Not authentication |

Unknown devices and invalid tokens should be rejected with policy violation code `1008`. Tokens must never be logged.

## 5. Application Lifecycle

### Current lifespan

Source: [`backend/main.py`](./backend/main.py)

```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    stop_event.clear()
    previous_handlers = _install_shutdown_logging()
    monitor_thread = start_monitor(settings, state, stop_event)
    logger.info("ATEM Tally started")
    try:
        yield
    except BaseException:
        logger.exception("Application lifespan exited because of an exception")
        raise
    finally:
        logger.warning(
            "Application shutdown started; stop_event=%s monitor_alive=%s",
            stop_event.is_set(),
            monitor_thread.is_alive(),
        )
        stop_event.set()
        monitor_thread.join(timeout=2)
        logger.info(
            "ATEM Tally stopped; monitor_alive=%s stop_event=%s",
            monitor_thread.is_alive(),
            stop_event.is_set(),
        )
        _restore_shutdown_handlers(previous_handlers)
```

### Current monitor creation

Source: [`backend/app/services/monitor.py`](./backend/app/services/monitor.py)

```python
def start_monitor(
    settings: Settings,
    state: MonitorStateStore,
    stop_event: threading.Event,
) -> threading.Thread:
    client = ATEMClient(settings, state)
    thread = threading.Thread(
        target=client.run,
        args=(stop_event,),
        name="atem-tally-monitor",
        daemon=True,
    )
    thread.start()
    return thread
```

The client reference is lost after `start_monitor()` returns.

### Problems

- FastAPI can signal only the thread, not the client.
- `thread.join(timeout=2)` blocks the event loop for up to two seconds.
- PyATEMMax is not disconnected.
- If the thread survives the timeout, shutdown still logs "stopped."
- The daemon thread may terminate abruptly when the process exits.
- PyATEMMax's child threads are created from this daemon thread and inherit daemon behavior.

### Recommended lifecycle

Introduce a small monitor handle containing:

```text
client
thread
stop_event
start()
stop()
```

Shutdown order:

1. Set `stop_event`.
2. Let `ATEMClient.run()` leave its loop.
3. In `ATEMClient.run()`'s `finally`, call `switcher.disconnect()`.
4. Await the monitor thread join using `asyncio.to_thread`.
5. If it exceeds a bounded timeout, log an explicit shutdown failure.

Do not call `disconnect()` simultaneously from the FastAPI event-loop thread and the monitor thread.

## 6. Configuration

### Current model

Source: [`backend/app/config.py`](./backend/app/config.py)

```python
@dataclass(frozen=True)
class Settings:
    atem_ip: str
    public_base_url: str
    camera_count: int
    camera_labels: tuple[str, ...]
    log_level: str
```

`load_settings`:

```python
def load_settings() -> Settings:
    camera_count = int(os.getenv("CAMERA_COUNT", "5"))
    labels = [
        value.strip()
        for value in os.getenv("CAMERA_LABELS", "").split(",")
        if value.strip()
    ]
    if len(labels) < camera_count:
        labels.extend(
            f"Camera {index}"
            for index in range(len(labels) + 1, camera_count + 1)
        )

    return Settings(
        atem_ip=os.getenv("ATEM_IP", "").strip(),
        public_base_url=os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/"),
        camera_count=camera_count,
        camera_labels=tuple(labels[:camera_count]),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
    )
```

### Current environment template

Source: [`backend/.env.example`](./backend/.env.example)

```dotenv
ATEM_IP=192.168.1.100
PUBLIC_BASE_URL=http://192.168.1.50:8001
CAMERA_COUNT=5
CAMERA_LABELS=Camera 1,Camera 2,Camera 3,Camera 4,Camera 5
LOG_LEVEL=INFO
```

### Minimal additional settings

Recommended:

```dotenv
ESP32_DEVICES_JSON=[{"device_id":"esp32-01","token":"<secret>","source":2}]
ESP32_HEARTBEAT_INTERVAL_SECONDS=5
ESP32_DEVICE_TIMEOUT_SECONDS=15
```

`ESP32_DEVICES_JSON` combines identity, token, and assignment while naturally permitting multiple entries later.

Validation requirements:

- Device IDs unique and non-empty.
- Tokens sufficiently long and unique.
- Assigned source exists in camera mapping.
- Heartbeat interval positive.
- Timeout greater than at least twice the heartbeat interval.
- Token omitted from `repr`, logs, API responses, and errors.

The real token belongs only in untracked `.env`, not `.env.example`.

### Dependencies

Current [`backend/requirements.txt`](./backend/requirements.txt) already contains everything needed for backend ESP32 support.

**No new Python package is required.**

Use standard-library:

- `json`
- `secrets.compare_digest`
- `time.monotonic`
- `dataclasses` or existing Pydantic

For Arduino/PlatformIO firmware, likely dependencies are:

- ESP32 `WiFi` library: included with the ESP32 Arduino core.
- `arduinoWebSockets`: WebSocket transport.
- `ArduinoJson`: validated JSON parsing.

If ESP-IDF is selected instead, its native WebSocket and JSON facilities can be used without those Arduino libraries.

## 7. Frontend Contract Compatibility

### Existing camera status contract

Source: [`frontend/src/contracts.ts`](./frontend/src/contracts.ts)

```typescript
export interface CameraMessage {
  event?: "pairing_replaced";
  operator_name?: string;
  camera_label?: string;
  connected?: boolean;
  status?: "program" | "preview" | "standby";
  message?: string;
}
```

The parser accepts only those three statuses:

```typescript
if (status !== "program" && status !== "preview" && status !== "standby") {
  throw new Error("Invalid camera status");
}
```

If the backend starts sending `"both"` first, the current frontend will reject and ignore the entire message.

### Camera rendering

Source: [`frontend/src/camera.ts`](./frontend/src/camera.ts)

```typescript
stateLabel.textContent = {
  program: "ON AIR",
  preview: "PREVIEW",
  standby: "STANDBY",
  disconnected: "DISCONNECTED",
}[status];
```

Required compatibility change:

- Add `"both"` to `CameraMessage.status`.
- Accept `"both"` in `parseCameraMessage`.
- Render it as `ON AIR + PREVIEW`.
- It may retain Program/red visual priority to avoid CSS redesign.

### Producer rendering

Source: [`frontend/src/producer.ts`](./frontend/src/producer.ts)

```typescript
item.className = `camera ${camera.on_air ? "onair" : camera.preview ? "preview" : ""}`;
status.textContent = camera.on_air ? "ON AIR" : camera.preview ? "PREVIEW" : "STANDBY";
```

The producer already receives independent booleans, but hides Preview when both are true.

Required change:

```text
if on_air and preview -> "ON AIR + PREVIEW"
else if on_air -> "ON AIR"
else if preview -> "PREVIEW"
else -> "STANDBY"
```

Program visual priority can remain unchanged.

### Shared WebSocket helper

[`frontend/src/shared.ts`](./frontend/src/shared.ts) requires no change for ESP32 or BOTH support.

The device protocol should remain separate from browser contracts.

## 8. Exact Minimal ESP32 WebSocket Protocol

### A. Connection and authentication

Endpoint:

```text
WS /ws/device/{device_id}
```

Handshake header:

```http
Authorization: Bearer <device-token>
```

Server processing:

1. Match `device_id` against configured devices.
2. Constant-time compare the token.
3. Verify assigned camera source exists.
4. Reject unknown/invalid devices before acceptance.
5. Accept and create a unique connection ID.

The device ID can be based on the ESP32 MAC address but should be normalized and explicitly configured.

### B. Initial tally message

Sent immediately after authentication:

```json
{
  "type": "tally",
  "version": 1,
  "sequence": 1,
  "device_id": "esp32-01",
  "source": 2,
  "camera_label": "Center_2",
  "atem_connected": true,
  "tally_valid": true,
  "program": false,
  "preview": true,
  "state": "preview"
}
```

`state` is a convenience value. The booleans remain authoritative.

Derivation:

| Connection/flags | State |
|---|---|
| ATEM unavailable or invalid state | `disconnected` |
| Program and Preview | `both` |
| Program only | `program` |
| Preview only | `preview` |
| Neither | `off` |

### C. Subsequent tally updates

Use the same complete `tally` message shape.

Send only when one of these changes:

- ATEM connection.
- Tally validity.
- Assigned source.
- Camera label.
- Program flag.
- Preview flag.

Complete messages are safer than deltas because an ESP32 reconnect or lost application message cannot leave partially stale state.

### D. Heartbeat

Device to server:

```json
{
  "type": "heartbeat",
  "version": 1,
  "sequence": 17,
  "uptime_ms": 184200
}
```

Recommended frequency: five seconds.

The server updates `last_seen` using `time.monotonic()`.

### E. Server acknowledgement

```json
{
  "type": "heartbeat_ack",
  "version": 1,
  "sequence": 17
}
```

The acknowledgement sequence matches the device heartbeat.

Malformed or unsupported client messages should receive an error or close with protocol error code `1002`.

### F. Disconnection detection

Mark the device disconnected when:

- The WebSocket closes.
- A send or receive raises `WebSocketDisconnect`.
- No valid heartbeat arrives before the configured timeout.
- Authentication or protocol validation fails.

Recommended timeout: 15 seconds for a five-second heartbeat.

For timeout, close with an application-specific code such as `4001`.

Registry cleanup must check the connection ID so an old connection cannot mark a newer reconnection offline.

### G. Reconnection

ESP32 behavior:

1. Immediately switch LED to the connecting/disconnected pattern.
2. Close/reset the old WebSocket object.
3. Reconnect using the same device ID and token.
4. Use bounded exponential backoff, for example 1, 2, 4, 8, then 15 seconds.
5. Add a small random delay to prevent synchronized retries later.
6. On connection, discard cached tally and wait for the immediate full message.
7. Reset backoff after successful authentication and first tally.

LED behavior:

| State | Blue LED |
|---|---|
| `off` | Off |
| `preview` | Slow blink |
| `program` | Fast blink |
| `both` | Program/fast blink initially |
| `disconnected`/connecting | Distinct double-blink or pulse |

LED timing must use nonblocking `millis()` logic. Network processing must never be delayed by `delay()`-based blinking.

## 9. Current Versus Proposed

| Area | Current | Proposed |
|---|---|---|
| ATEM state | Connected plus potentially stale buses | Atomic valid/fail-safe snapshot |
| Camera mapping | Sequential `1..count` | Explicit source-to-label definitions |
| Device identity | None | Configured unique device ID |
| Device authentication | None | Per-device bearer token |
| Assignment | Phone pairing token | Server-owned device-to-source mapping |
| Device status | None | Separate locked registry |
| Device messages | None | Versioned full tally messages |
| Program/Preview | Independent internally | Independent throughout device protocol |
| BOTH | Lost in phone UI | Explicit `both` state |
| Heartbeat | None | Device heartbeat plus server acknowledgement |
| Shutdown | Stops polling thread only | Stops thread and disconnects PyATEMMax |
| Reconnection | Browser only | ESP32 bounded automatic reconnect |

## 10. Exact Files Requiring Modification

### Backend

1. [`backend/app/atem/client.py`](./backend/app/atem/client.py)  
   Atomic fail-safe states, `tally_valid`, interruptible wait, and `disconnect()`.

2. [`backend/app/atem/mapping.py`](./backend/app/atem/mapping.py)  
   Explicit camera definitions and sparse source lookup.

3. [`backend/app/config.py`](./backend/app/config.py)  
   Parse and validate device registrations, heartbeat, timeout, and improved mapping.

4. [`backend/app/models.py`](./backend/app/models.py)  
   `tally_valid`, device status, device protocol models.

5. [`backend/app/state.py`](./backend/app/state.py)  
   New independent device registry.

6. [`backend/app/routes.py`](./backend/app/routes.py)  
   `/ws/device/{device_id}`, authentication, heartbeat, BOTH status, and mapping lookup.

7. [`backend/app/services/monitor.py`](./backend/app/services/monitor.py)  
   Return/manage both client and thread.

8. [`backend/main.py`](./backend/main.py)  
   Nonblocking bounded monitor shutdown.

9. [`backend/.env.example`](./backend/.env.example)  
   Document settings using placeholders only.

10. [`README.md`](./README.md)  
    Document protocol, provisioning, and test procedure.

### Frontend

11. [`frontend/src/contracts.ts`](./frontend/src/contracts.ts)  
    Accept `"both"`.

12. [`frontend/src/camera.ts`](./frontend/src/camera.ts)  
    Render BOTH without redesign.

13. [`frontend/src/producer.ts`](./frontend/src/producer.ts)  
    Display both flags correctly.

14. [`frontend/dist/`](./frontend/dist/)  
    Regenerate compiled JavaScript.

### Repository hygiene

15. [`.gitignore`](./.gitignore)  
    Exclude active `.env` and runtime logs before adding device secrets.

### New files required

- Backend protocol/device tests.
- ESP32 firmware source and manifest/configuration.
- Preferably a secret-free firmware configuration template.

[`backend/requirements.txt`](./backend/requirements.txt) should not require modification.

## 11. Potential Breaking Changes

1. Sending `"both"` before updating `contracts.ts` causes phone messages to be rejected.
2. Replacing `CAMERA_COUNT/CAMERA_LABELS` without legacy fallback breaks current `.env`.
3. Sparse source IDs break all existing `source - 1` indexing in routes.
4. Clearing `cameras` entirely on disconnect makes producer cards disappear; retain cameras with false flags.
5. Changing `/ws/camera/{token}` payload shape would break the phone; keep it backward-compatible.
6. Adding fields to `/api/status` is safe because current frontend parsers ignore unknown fields.
7. Device tokens in query strings could leak; use headers.
8. Duplicate connections can corrupt device status unless cleanup is connection-ID aware.
9. Calling PyATEMMax `disconnect()` concurrently from two threads may race; centralize it in `ATEMClient.run()`.

## 12. Recommended Implementation Order

1. Add validated camera/device configuration models with legacy camera fallback.
2. Correct stale-state clearing and introduce `tally_valid`.
3. Correct ATEM shutdown and monitor ownership.
4. Add protocol Pydantic models.
5. Add the separate device registry.
6. Implement authenticated `/ws/device/{device_id}`.
7. Add heartbeat, timeout, and duplicate-connection handling.
8. Add focused backend tests for authentication, initial state, BOTH, timeout, and reconnection.
9. Update phone/producer BOTH compatibility and rebuild `dist`.
10. Implement ESP32 firmware.
11. Test with synthetic state before connecting hardware.
12. Run the ATEM -> backend -> phone + one ESP32 bench test.

## 13. Additional Issues Discovered

- `backend/app/routes.py` imports `Response` but does not use it.
- `PairingStore.get` appears unused.
- Configuration currently has limited validation; malformed `CAMERA_COUNT` fails during import.
- Pairing creation remains unauthenticated.
- Current WebSockets resend unchanged state continuously.
- There are no automated test files.
- Current monitor shutdown can report stopped even when its thread remains alive.
- Device secrets must not be added while the active `.env` remains tracked.
