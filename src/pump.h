// Насос. Лише цей модуль керує піном PUMP: окрема задача FreeRTOS вимикає насос
// за поплавком, кнопкою, тайм-аутом або якщо loop() завис (див. lib/pump_guard).
#pragma once
#include <pump_guard.h>

namespace Pump {

void begin();
void start();
void stop();
void feed();  // викликати в кожному loop()

PumpTrip takeTrip();  // чому захист зупинив насос; None, якщо не зупиняв

}  // namespace Pump
