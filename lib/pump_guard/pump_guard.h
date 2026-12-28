// Незалежний захист насоса.
//
// Автомат доливу (lib/refill) працює в loop(), а той може надовго зависнути: на з'єднанні
// з брокером, на датчику. Захист викликається з окремої задачі FreeRTOS (src/pump.cpp)
// і вимикає насос сам, навіть коли loop() не відповідає.
//
// Чиста логіка без Arduino, перевіряється юніт-тестами на ПК (pio test -e test).
#pragma once

enum class PumpTrip {
  None,
  Float,    // поплавок: вода вгорі
  Button,   // натиснуто кнопку
  Timeout,  // насос працює надто довго
  Stalled,  // loop() не подає ознак життя
};

struct PumpGuardConfig {
  unsigned long maxRunMs;   // найдовша робота насоса
  unsigned long stallMs;    // скільки loop() може мовчати
  unsigned long confirmMs;  // скільки має триматися сигнал поплавка чи кнопки (антибрязкіт)
};

class PumpGuard {
 public:
  explicit PumpGuard(const PumpGuardConfig& config) : config_(config) {}

  void start(unsigned long now);
  void stop();                   // звичайна зупинка з loop(), без спрацювання захисту
  void feed(unsigned long now);  // "loop() живий"

  // Викликати часто. Повертає, чи має насос працювати
  bool update(unsigned long now, bool floatHigh, bool buttonDown);

  bool on() const { return on_; }

  // Причина аварійної зупинки; повертається один раз. Після спрацювання насос
  // лишається вимкненим до нового start()
  PumpTrip takeTrip();

 private:
  void trip(PumpTrip reason);
  bool confirmed(bool active, bool& seen, unsigned long& since, unsigned long now) const;

  PumpGuardConfig config_;
  bool on_ = false;
  PumpTrip trip_ = PumpTrip::None;
  unsigned long startedAt_ = 0;
  unsigned long lastFeed_ = 0;
  bool floatSeen_ = false;
  bool buttonSeen_ = false;
  unsigned long floatSince_ = 0;
  unsigned long buttonSince_ = 0;
};
