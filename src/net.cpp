#include "net.h"

#include <PubSubClient.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <WiFiManager.h>
#include <outbox.h>

#include "ca_certs.h"
#include "config.h"

namespace {
WiFiClient plainClient;
WiFiClientSecure tlsClient;  // шифроване з'єднання з перевіркою сертифіката брокера
PubSubClient mqtt;
Net::MessageHandler messageHandler = nullptr;
void (*portalCallback)(const char*) = nullptr;
char apPassword[9];
String topicPrefix;  // "smartfeeder/<DEVICE_ID>/"
Outbox outbox(Config::OUTBOX_SIZE);
unsigned long connectedAt = 0;
unsigned long lastStatusAt = 0;

// Retained-статус пристрою. "offline" замість нас публікує брокер (MQTT Last Will),
// коли зв'язок обривається.
constexpr const char* STATUS_ONLINE = "{\"online\":true}";
constexpr const char* STATUS_OFFLINE = "{\"online\":false}";

void publishOnline() {
  lastStatusAt = millis();
  mqtt.publish((topicPrefix + "status").c_str(), STATUS_ONLINE, true);
}

void onMqttMessage(char* topic, byte* payload, unsigned int length) {
  if (!messageHandler) return;
  String t(topic);
  if (!t.startsWith(topicPrefix)) return;
  messageHandler(t.c_str() + topicPrefix.length(), payload, length);
}

// Якщо Wi-Fi немає (наприклад, роутер увімкнувся пізніше за ESP32),
// періодично пробуємо підключитися до збереженої мережі.
void maintainWifi() {
  static unsigned long lastTry = 0;
  if (WiFi.status() == WL_CONNECTED) return;
  if (millis() - lastTry < Config::WIFI_RETRY_MS) return;
  lastTry = millis();
  Serial.println("WiFi lost, reconnecting...");
  if (WiFi.getMode() != WIFI_STA) WiFi.mode(WIFI_STA);  // вимкнути точку доступу після порталу
  WiFi.begin();  // без параметрів: мережа і пароль, збережені WiFiManager
}

void maintainMqtt() {
  static unsigned long lastAttempt = 0;
  if (mqtt.connected()) return;
  if (millis() - lastAttempt < Config::MQTT_RETRY_MS) return;

  Serial.printf("Connecting MQTT %s:%u (%s)...", Config::MQTT_SERVER, Config::MQTT_PORT,
                Config::MQTT_USE_TLS ? "TLS" : "plain");
  const char* user = Config::MQTT_USER[0] ? Config::MQTT_USER : nullptr;
  const char* pass = user ? Config::MQTT_PASS : nullptr;
  bool ok = mqtt.connect(Config::DEVICE_ID, user, pass, (topicPrefix + "status").c_str(), 1, true, STATUS_OFFLINE);
  lastAttempt = millis();  // після спроби: інакше довга невдала спроба одразу починала б наступну
  if (ok) {
    Serial.println("connected");
    mqtt.subscribe((topicPrefix + "cmd").c_str());
    mqtt.subscribe((topicPrefix + "bot").c_str());
    connectedAt = millis();
    publishOnline();
  } else {
    // rc=-2: немає з'єднання (адреса, порт, TLS); rc=4: неправильний логін/пароль; rc=5: немає дозволу
    Serial.print("failed rc=");
    Serial.println(mqtt.state());
    if (Config::MQTT_USE_TLS) {
      char err[100];
      if (tlsClient.lastError(err, sizeof(err)) != 0) Serial.printf("TLS error: %s\n", err);
    }
  }
}

// Повідомлення, що накопичилися без зв'язку: по одному за виклик
void flushOutbox() {
  if (outbox.empty() || !mqtt.connected()) return;
  const OutboxMessage& m = outbox.front();
  std::string payload = m.payload;
  if (!hasTimestamp(payload)) {
    uint32_t epoch = Net::epochTime();
    if (epoch) payload = withTimestamp(payload, epoch - (millis() / 1000 - m.uptimeS));
    else if (millis() - connectedAt < Config::NTP_WAIT_MS) return;  // час ось-ось синхронізується
  }
  std::string topic = std::string(topicPrefix.c_str()) + m.subtopic;
  bool sent = mqtt.publish(topic.c_str(), reinterpret_cast<const uint8_t*>(payload.data()), payload.size(), false);
  if (sent || mqtt.connected()) outbox.pop();  // не надіслано, а зв'язок є: завелике, повтор не допоможе
}
}  // namespace

namespace Net {

bool connectWifi(void (*onPortalStart)(const char*)) {
#ifdef WOKWI_SIM
  // У симуляторі Wokwi немає телефона для порталу WiFiManager,
  // тому підключаємося напряму до його віртуальної мережі.
  (void)onPortalStart;
  WiFi.mode(WIFI_STA);
  WiFi.begin("Wokwi-GUEST", "", 6);
  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 15000) delay(250);
  bool ok = WiFi.status() == WL_CONNECTED;
  Serial.println(ok ? "WiFi connected (Wokwi)" : "WiFi connect fail (Wokwi)");
  return ok;
#else
  portalCallback = onPortalStart;
  WiFi.mode(WIFI_STA);  // з увімкненим радіо esp_random() дає справді випадкові числа
  snprintf(apPassword, sizeof(apPassword), "%08u", (unsigned)(esp_random() % 100000000u));
  WiFiManager wm;
  wm.setConfigPortalTimeout(Config::PORTAL_TIMEOUT_S);
  wm.setAPCallback([](WiFiManager*) {
    Serial.printf("WiFi portal: %s, password %s\n", Config::AP_NAME, apPassword);
    if (portalCallback) portalCallback(apPassword);
  });
  if (!wm.autoConnect(Config::AP_NAME, apPassword)) {
    Serial.println("WiFi connect fail - continuing without WiFi");
    WiFi.mode(WIFI_STA);  // далі maintainWifi() пробуватиме підключитися у фоні
    return false;
  }
  WiFi.setAutoReconnect(true);
  Serial.print("WiFi connected, IP: ");
  Serial.println(WiFi.localIP());
  return true;
#endif
}

void beginMqtt(MessageHandler handler) {
  messageHandler = handler;
  topicPrefix = String(Config::TOPIC_ROOT) + "/" + Config::DEVICE_ID + "/";
  if (Config::MQTT_USE_TLS) {
    tlsClient.setCACert(MQTT_CA_CERTS);
    tlsClient.setTimeout(Config::NET_TIMEOUT_S);  // у секундах
    tlsClient.setHandshakeTimeout(Config::NET_TIMEOUT_S);
    mqtt.setClient(tlsClient);
  } else {
    mqtt.setClient(plainClient);
  }
  mqtt.setServer(Config::MQTT_SERVER, Config::MQTT_PORT);
  mqtt.setSocketTimeout(Config::MQTT_SOCKET_TIMEOUT_S);
  mqtt.setBufferSize(640);  // 512 байт JSON + топік
  mqtt.setCallback(onMqttMessage);
}

void beginClock() {
  // Час у UTC; у місцевий його переводить бот
  configTime(0, 0, Config::NTP_SERVER_1, Config::NTP_SERVER_2);
}

uint32_t epochTime() {
  time_t now = time(nullptr);
  return now > Config::MIN_VALID_EPOCH ? (uint32_t)now : 0;
}

void loop(bool allowConnect) {
  if (allowConnect) maintainWifi();
  if (WiFi.status() != WL_CONNECTED) return;
  if (allowConnect) maintainMqtt();
  if (!mqtt.connected()) return;
  mqtt.loop();
  if (millis() - lastStatusAt >= Config::STATUS_REPUBLISH_MS) publishOnline();
  flushOutbox();
}

bool wifiConnected() { return WiFi.status() == WL_CONNECTED; }

bool mqttConnected() { return mqtt.connected(); }

bool publish(const char* subtopic, JsonDocument& doc) {
  char buf[512];
  size_t n = serializeJson(doc, buf, sizeof(buf));
  // Непорожня черга теж означає "в чергу": порядок подій має зберегтися
  if (!(wifiConnected() && mqtt.connected()) || !outbox.empty()) {
    Serial.printf("Queued %s : %s\n", subtopic, buf);
    outbox.push(subtopic, std::string(buf, n), millis() / 1000);
    return false;
  }
  String topic = topicPrefix + subtopic;
  Serial.printf("Publishing to %s : %s\n", topic.c_str(), buf);
  // Перевантаження з uint8_t* і довжиною: повідомлення НЕ retained
  if (mqtt.publish(topic.c_str(), reinterpret_cast<const uint8_t*>(buf), n, false)) return true;
  outbox.push(subtopic, std::string(buf, n), millis() / 1000);
  return false;
}

void resetWifiSettings() {
  WiFiManager wm;
  wm.resetSettings();
}

}  // namespace Net
