#include "pump.h"

#include <Arduino.h>

#include "config.h"

namespace {
PumpGuard guard(PumpGuardConfig{
    Config::REFILL_MAX_RUN_MS,
    Config::PUMP_STALL_MS,
    Config::PUMP_CONFIRM_MS,
});
// Стан спільний для loop() (ядро 1) і задачі захисту (ядро 0)
portMUX_TYPE mux = portMUX_INITIALIZER_UNLOCKED;

void apply() { digitalWrite(Pins::PUMP, guard.on() ? HIGH : LOW); }

void guardTask(void*) {
  for (;;) {
    bool floatHigh = digitalRead(Pins::FLOAT_SW) == Config::FLOAT_ACTIVE_LEVEL;
    bool buttonDown = digitalRead(Pins::BUTTON) == LOW;
    portENTER_CRITICAL(&mux);
    // Час беремо всередині секції: інакше start() з іншого ядра міг би виявитися "в майбутньому"
    guard.update(millis(), floatHigh, buttonDown);
    apply();
    portEXIT_CRITICAL(&mux);
    vTaskDelay(pdMS_TO_TICKS(Config::PUMP_GUARD_PERIOD_MS));
  }
}
}  // namespace

namespace Pump {

void begin() {
  pinMode(Pins::PUMP, OUTPUT);
  digitalWrite(Pins::PUMP, LOW);
  pinMode(Pins::FLOAT_SW, INPUT);
  // Без захисту насосом керувати не можна, тому без задачі далі не йдемо
  if (xTaskCreatePinnedToCore(guardTask, "pumpGuard", 3072, nullptr, 5, nullptr, 0) != pdPASS) ESP.restart();
}

void start() {
  portENTER_CRITICAL(&mux);
  guard.start(millis());
  apply();
  portEXIT_CRITICAL(&mux);
}

void stop() {
  portENTER_CRITICAL(&mux);
  guard.stop();
  apply();
  portEXIT_CRITICAL(&mux);
}

void feed() {
  portENTER_CRITICAL(&mux);
  guard.feed(millis());
  portEXIT_CRITICAL(&mux);
}

PumpTrip takeTrip() {
  portENTER_CRITICAL(&mux);
  PumpTrip t = guard.takeTrip();
  portEXIT_CRITICAL(&mux);
  return t;
}

}  // namespace Pump
