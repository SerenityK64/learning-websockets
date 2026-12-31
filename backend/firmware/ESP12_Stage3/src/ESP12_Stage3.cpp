#include <Arduino.h>
#include <ESP8266WiFi.h>
#include <WebSocketsClient.h>
#include <ArduinoJson.h>
#include <Adafruit_NeoPixel.h>

// ========================================
// 1. CONFIGURATION
// ========================================

const char* WIFI_SSID = "BAGC_WLAN_2_5";
const char* WIFI_PASSWORD = "B3thel@12LW";

// FastAPI backend running on your Mac
const char* SERVER_HOST = "172.16.100.50";
const uint16_t SERVER_PORT = 8001;

// Device identity (must match backend .env)
const char* DEVICE_ID = "esp12-03";
const char* DEVICE_TOKEN = "REPLACE_WITH_YOUR_SECRET_TOKEN_3";

// Backend WebSocket endpoint
const char* WS_PATH = "/ws/device/esp12-03";

// Onboard blue LED
#define LED_PIN 2

// External RGB LED strip
#define STRIP_PIN D2
#define STRIP_COUNT 3

Adafruit_NeoPixel strip(
  STRIP_COUNT,
  STRIP_PIN,
  NEO_GRB + NEO_KHZ800
);

// Timing
const unsigned long HEARTBEAT_INTERVAL = 5000;
const unsigned long ACK_TIMEOUT = 15000;
const unsigned long WIFI_RETRY_INTERVAL = 5000;

// ========================================
// 2. GLOBAL OBJECTS
// ========================================

WebSocketsClient webSocket;

bool wifiConnected = false;
bool websocketConnected = false;
bool tallyReceived = false;
uint32_t lastStripColor = 0;
bool stripInitialized = false;
String previousTallyState = "";

String tallyState = "disconnected";

unsigned long lastHeartbeat = 0;
unsigned long lastHeartbeatAck = 0;
unsigned long lastWiFiAttempt = 0;
unsigned long lastLedUpdate = 0;

uint32_t heartbeatSequence = 0;

bool ledState = false;

// Static header buffer
char authHeader[256];

// ========================================
// 3. LED CONTROL
// ========================================

void setAllStripLEDs(uint32_t color) {

  for (int i = 0; i < STRIP_COUNT; i++) {
    strip.setPixelColor(i, color);
  }

  strip.show();
}



void updateLED() {
  unsigned long now = millis();
  if (tallyState != previousTallyState) {
  previousTallyState = tallyState;
  lastLedUpdate = now;
  ledState = false;
}
  bool outputState = false;
  uint32_t stripColor = strip.Color(0, 0, 0); // OFF

  // PROGRAM or BOTH = Solid RED
  if (tallyState == "program" || tallyState == "both") {
    outputState = true;
    stripColor = strip.Color(255, 0, 0);
  }

  // OFF = No light
  else if (tallyState == "off") {
    outputState = false;
    stripColor = strip.Color(0, 0, 0);
  }

  // PREVIEW = Solid GREEN
  else if (tallyState == "preview") {
    outputState = true;
    stripColor = strip.Color(0, 255, 0);
  }

  // DISCONNECTED / INVALID = Fast blinking BLUE
  else {
    if (now - lastLedUpdate >= 150) {
      lastLedUpdate = now;
      ledState = !ledState;
    }

    outputState = ledState;

    if (outputState) {
      stripColor = strip.Color(0, 0, 255);
    }
  }

  // Onboard ESP32 LED
  digitalWrite(LED_PIN, outputState ? LOW : HIGH);

  // External RGB LED strip
  if (!stripInitialized || stripColor != lastStripColor) {
    setAllStripLEDs(stripColor);
    lastStripColor = stripColor;
    stripInitialized = true;
  }
}

// ========================================
// 4. SEND HEARTBEAT
// ========================================

void sendHeartbeat() {

  JsonDocument doc;

  doc["type"] = "heartbeat";
  doc["version"] = 1;
  doc["sequence"] = ++heartbeatSequence;
  doc["uptime_ms"] = millis();

  String message;

  serializeJson(doc, message);

  webSocket.sendTXT(message);

  Serial.print("Heartbeat sent: ");
  Serial.println(heartbeatSequence);

  lastHeartbeat = millis();
}

// ========================================
// 5. WEBSOCKET EVENT HANDLER
// ========================================

void webSocketEvent(
  WStype_t type,
  uint8_t* payload,
  size_t length
) {

  switch (type) {

    case WStype_CONNECTED:

      websocketConnected = true;
      tallyReceived = false;

      tallyState = "disconnected";

      lastHeartbeat = millis();
      lastHeartbeatAck = millis();

      Serial.println();
      Serial.println("WebSocket Connected!");
      Serial.println("Waiting for initial tally...");

      break;


    case WStype_DISCONNECTED:

      websocketConnected = false;
      tallyReceived = false;

      tallyState = "disconnected";

      Serial.println("WebSocket Disconnected!");

      break;


    case WStype_TEXT: {

      JsonDocument doc;

      DeserializationError error =
        deserializeJson(doc, payload, length);

      if (error) {
        Serial.print("JSON Error: ");
        Serial.println(error.c_str());
        break;
      }

      const char* messageType = doc["type"] | "";

      // --------------------------------
      // TALLY MESSAGE
      // --------------------------------

      if (strcmp(messageType, "tally") == 0) {

        const char* receivedDevice =
          doc["device_id"] | "";

        int source = doc["source"] | -1;

        if (strcmp(receivedDevice, DEVICE_ID) != 0 ||
            source != 3) {

          Serial.println("Unexpected device/source!");
          break;
        }

        bool atemConnected =
          doc["atem_connected"] | false;

        bool tallyValid =
          doc["tally_valid"] | false;

        const char* receivedState =
          doc["state"] | "disconnected";

        tallyReceived = true;

        if (!atemConnected || !tallyValid) {
          tallyState = "disconnected";
        }
        else {
          tallyState = receivedState;
        }

        Serial.println();
        Serial.println("========== TALLY UPDATE ==========");

        Serial.print("Device: ");
        Serial.println(receivedDevice);

        Serial.print("Camera: ");
        Serial.println(doc["camera_label"] | "");

        Serial.print("ATEM Connected: ");
        Serial.println(atemConnected);

        Serial.print("Tally Valid: ");
        Serial.println(tallyValid);

        Serial.print("Program: ");
        Serial.println(doc["program"] | false);

        Serial.print("Preview: ");
        Serial.println(doc["preview"] | false);

        Serial.print("State: ");
        Serial.println(tallyState);

        Serial.println("==================================");

        break;
      }


      // --------------------------------
      // HEARTBEAT ACKNOWLEDGEMENT
      // --------------------------------

      if (strcmp(messageType, "heartbeat_ack") == 0) {

        uint32_t sequence =
          doc["sequence"] | 0;

        lastHeartbeatAck = millis();

        Serial.print("Heartbeat ACK: ");
        Serial.println(sequence);

        break;
      }

      Serial.println("Unknown message received.");

      break;
    }


    case WStype_ERROR:

      Serial.println("WebSocket Error!");

      break;


    default:
      break;
  }
}

// ========================================
// 6. WIFI CONNECTION MANAGEMENT
// ========================================

void manageWiFi() {

  if (WiFi.status() == WL_CONNECTED || websocketConnected) {

    if (!wifiConnected) {

      wifiConnected = true;

      Serial.println();
      Serial.println("WiFi Connected!");

      Serial.print("IP Address: ");
      Serial.println(WiFi.localIP());

      Serial.print("MAC Address: ");
      Serial.println(WiFi.macAddress());

    }

    return;
  }

  if (wifiConnected) {

    wifiConnected = false;

    websocketConnected = false;
    tallyReceived = false;

    tallyState = "disconnected";

    Serial.println("WiFi Disconnected!");

  }

  unsigned long now = millis();

  if (now - lastWiFiAttempt >= WIFI_RETRY_INTERVAL) {

    lastWiFiAttempt = now;

    Serial.println("Reconnecting to WiFi...");

    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  }
}

// ========================================
// 7. SETUP
// ========================================

void setup() {

  Serial.begin(115200);

  pinMode(LED_PIN, OUTPUT);

  digitalWrite(LED_PIN, LOW);
  // Initialize external RGB strip
  strip.begin();

  strip.setBrightness(30);

  strip.clear();

  strip.show();

  Serial.println();
  Serial.println("================================");
  Serial.println("ESP12E TALLY CLIENT");
  Serial.println("Device: esp12-03");
  Serial.println("Camera: Stage_3");
  Serial.println("ATEM Source: 3");
  Serial.println("================================");

  // Prepare authentication header
  snprintf(
    authHeader,
    sizeof(authHeader),
    "Authorization: Bearer %s\r\n",
    DEVICE_TOKEN
  );

  WiFi.mode(WIFI_STA);

  WiFi.setAutoReconnect(true);

  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  Serial.println("Connecting to WiFi...");
}

// ========================================
// 8. MAIN LOOP
// ========================================

void loop() {

  manageWiFi();

  // Start WebSocket once WiFi is available
  static bool websocketStarted = false;

  if (wifiConnected && !websocketStarted) {

    Serial.println("Starting WebSocket...");

    webSocket.setExtraHeaders(authHeader);

    webSocket.begin(
      SERVER_HOST,
      SERVER_PORT,
      WS_PATH
    );

    webSocket.onEvent(webSocketEvent);

    webSocket.setReconnectInterval(3000);

    websocketStarted = true;
  }

  // Process WebSocket events
  if (websocketStarted) {
    webSocket.loop();
  }

  unsigned long now = millis();

  // Send heartbeat every 5 seconds
  if (websocketConnected &&
      now - lastHeartbeat >= HEARTBEAT_INTERVAL) {

    sendHeartbeat();
  }

  // Detect missing heartbeat acknowledgements
  if (websocketConnected &&
      now - lastHeartbeatAck >= ACK_TIMEOUT) {

    Serial.println("Heartbeat ACK timeout!");
    Serial.println("Restarting WebSocket connection...");

    websocketConnected = false;
    tallyReceived = false;

    tallyState = "disconnected";

    webSocket.disconnect();
  }

  // If connected but no initial tally has arrived,
  // keep the LED in disconnected warning mode.
  if (!wifiConnected ||
      !websocketConnected ||
      !tallyReceived) {

    if (tallyState != "disconnected") {
      tallyState = "disconnected";
    }
  }

  updateLED();

  delay(5);
}
