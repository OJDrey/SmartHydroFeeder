// Юніт-тести захисту насоса. Запуск на ПК: pio test -e test
#include <unity.h>

#include "pump_guard.h"

#define ASSERT_TRIP(expected, actual) TEST_ASSERT_EQUAL_INT((int)(expected), (int)(actual))

static const PumpGuardConfig CONFIG = {60000, 3000, 30};

void setUp() {}
void tearDown() {}

void test_off_until_started() {
  PumpGuard g(CONFIG);
  TEST_ASSERT_FALSE(g.update(0, false, false));
  g.start(0);
  TEST_ASSERT_TRUE(g.update(10, false, false));
}

void test_float_stops_and_latches() {
  PumpGuard g(CONFIG);
  g.start(0);
  TEST_ASSERT_TRUE(g.update(100, true, false));
  TEST_ASSERT_FALSE(g.update(130, true, false));
  TEST_ASSERT_FALSE(g.update(200, false, false));  // поплавок опустився, але насос сам не вмикається
  g.feed(210);
  TEST_ASSERT_FALSE(g.update(220, false, false));
  ASSERT_TRIP(PumpTrip::Float, g.takeTrip());
  ASSERT_TRIP(PumpTrip::None, g.takeTrip());
}

void test_short_glitch_is_ignored() {
  PumpGuard g(CONFIG);
  g.start(0);
  g.update(100, true, true);
  g.update(110, false, false);
  TEST_ASSERT_TRUE(g.update(140, true, true));
}

void test_button_stops() {
  PumpGuard g(CONFIG);
  g.start(0);
  g.update(100, false, true);
  TEST_ASSERT_FALSE(g.update(130, false, true));
  ASSERT_TRIP(PumpTrip::Button, g.takeTrip());
}

void test_stalled_loop_stops_pump() {
  PumpGuard g(CONFIG);
  g.start(0);
  g.feed(1000);
  TEST_ASSERT_TRUE(g.update(3999, false, false));
  TEST_ASSERT_FALSE(g.update(4000, false, false));
  ASSERT_TRIP(PumpTrip::Stalled, g.takeTrip());
}

void test_timeout() {
  PumpGuard g(CONFIG);
  g.start(0);
  g.feed(59000);
  TEST_ASSERT_TRUE(g.update(59999, false, false));
  TEST_ASSERT_FALSE(g.update(60000, false, false));
  ASSERT_TRIP(PumpTrip::Timeout, g.takeTrip());
}

void test_normal_stop_is_not_a_trip() {
  PumpGuard g(CONFIG);
  g.start(0);
  g.stop();
  TEST_ASSERT_FALSE(g.update(10, false, false));
  ASSERT_TRIP(PumpTrip::None, g.takeTrip());
}

void test_millis_overflow() {
  PumpGuard g(CONFIG);
  unsigned long t = (unsigned long)-1000;
  g.start(t);
  g.feed(t + 1500);
  TEST_ASSERT_TRUE(g.update(t + 2000, false, false));
  TEST_ASSERT_FALSE(g.update(t + 4500, false, false));
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_off_until_started);
  RUN_TEST(test_float_stops_and_latches);
  RUN_TEST(test_short_glitch_is_ignored);
  RUN_TEST(test_button_stops);
  RUN_TEST(test_stalled_loop_stops_pump);
  RUN_TEST(test_timeout);
  RUN_TEST(test_normal_stop_is_not_a_trip);
  RUN_TEST(test_millis_overflow);
  return UNITY_END();
}
