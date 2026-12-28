// SmartHydroFeeder: розумна поїлка для дрібних домашніх тварин (ESP32).
// Тут лише збирання модулів докупи; логіка розкладена по файлах:
//   config.h            піни та константи
//   settings.*          налаштування в NVS
//   level_sensor.h      інтерфейс датчика рівня
//   ultrasonic_sensor.* HC-SR04
//   scale_sensor.*      тензодатчик з HX711
//   lib/refill/         автомат доливу (чиста логіка, покрита тестами)
//   lib/pump_guard/     незалежний захист насоса (чиста логіка, покрита тестами)
//   lib/outbox/         черга повідомлень без зв'язку (чиста логіка, покрита тестами)
//   pump.*              керування насосом і задача захисту
//   buzzer.*            зумер
//   button.*            кнопка з антибрязкотом
//   screen.*            екрани OLED
//   net.*               Wi-Fi і MQTT
//   feeder.*            логіка поїлки
#include <Arduino.h>
#include <esp_task_wdt.h>

#include "button.h"
#include "config.h"
#include "feeder.h"
#include "net.h"
#include "screen.h"
#include "settings.h"

// Датчик рівня вибирається прапорцем збірки USE_SCALE_SENSOR (див. platformio.ini)
#ifdef USE_SCALE_SENSOR
#include "scale_sensor.h"
static ScaleSensor levelSensor(Pins::HX711_DT, Pins::HX711_SCK, settings.scaleOffset, settings.scaleFactor,
                               settings.capacityMl);
#else
#include "ultrasonic_sensor.h"
static UltrasonicSensor levelSensor(Pins::TRIG, Pins::ECHO, settings.heightCm);
#endif
static Button button(Pins::BUTTON, Config::DEBOUNCE_MS, Config::LONG_PRESS_MS);

// Кнопка, затиснута під час увімкнення і втримана 3 с, стирає збережену мережу Wi-Fi
static void checkWifiReset() {
  Screen::showWifiResetPrompt();
  unsigned long start = millis();
  while (millis() - start < Config::WIFI_RESET_HOLD_MS + 1000) {
    if (!button.isPressed()) return;
    if (millis() - start >= Config::WIFI_RESET_HOLD_MS) {
      Net::resetWifiSettings();
      Screen::showWifiResetDone();
      delay(1500);
      ESP.restart();
    }
    delay(20);
  }
}

void setup() {
  Serial.begin(115200);
  loadSettings();
  Feeder::begin(levelSensor, button);  // першим ділом вимикає насос
  levelSensor.begin();
  button.begin();

  if (!Screen::begin()) {
    // Лише брак пам'яті для кадру; від'єднаний дисплей роботі не заважає
    Serial.println("OLED buffer allocation failed, restarting");
    delay(1000);
    ESP.restart();
  }

  if (button.isPressed()) checkWifiReset();

  Screen::showMain();
  bool wifiOk = Net::connectWifi(Screen::showPortalInfo);
  Net::beginMqtt(Feeder::onMessage);
  Net::beginClock();

  if (wifiOk) Screen::showMain();
  else Screen::showError("WiFi connect fail");

  // Якщо loop() зависне назавжди, плата перезапуститься. Вмикаємо після порталу Wi-Fi:
  // він блокує setup() до 3 хв
  esp_task_wdt_init(Config::LOOP_WATCHDOG_S, true);
  enableLoopWDT();
}

void loop() {
  Net::loop(!Feeder::refilling());

  unsigned long now = millis();
  ButtonEvent event = button.poll(now);
  if (event != ButtonEvent::None) Feeder::onButton(event, now);

  Feeder::loop(now);
  Screen::update(now);

  delay(10);
}
