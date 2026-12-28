#include "pump_guard.h"

void PumpGuard::start(unsigned long now) {
  on_ = true;
  trip_ = PumpTrip::None;
  startedAt_ = now;
  lastFeed_ = now;
  floatSeen_ = false;
  buttonSeen_ = false;
}

void PumpGuard::stop() {
  on_ = false;
  trip_ = PumpTrip::None;
}

void PumpGuard::feed(unsigned long now) { lastFeed_ = now; }

bool PumpGuard::confirmed(bool active, bool& seen, unsigned long& since, unsigned long now) const {
  if (!active) {
    seen = false;
    return false;
  }
  if (!seen) {
    seen = true;
    since = now;
  }
  return now - since >= config_.confirmMs;
}

bool PumpGuard::update(unsigned long now, bool floatHigh, bool buttonDown) {
  if (!on_) return false;
  if (confirmed(floatHigh, floatSeen_, floatSince_, now)) trip(PumpTrip::Float);
  else if (confirmed(buttonDown, buttonSeen_, buttonSince_, now)) trip(PumpTrip::Button);
  else if (now - lastFeed_ >= config_.stallMs) trip(PumpTrip::Stalled);
  else if (now - startedAt_ >= config_.maxRunMs) trip(PumpTrip::Timeout);
  return on_;
}

PumpTrip PumpGuard::takeTrip() {
  PumpTrip t = trip_;
  trip_ = PumpTrip::None;
  return t;
}

void PumpGuard::trip(PumpTrip reason) {
  on_ = false;
  trip_ = reason;
}
