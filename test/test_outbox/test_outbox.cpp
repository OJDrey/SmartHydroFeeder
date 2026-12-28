// Юніт-тести черги повідомлень. Запуск на ПК: pio test -e test
#include <unity.h>

#include "outbox.h"

void setUp() {}
void tearDown() {}

void test_keeps_order() {
  Outbox box(3);
  box.push("alert", "{\"a\":1}", 1);
  box.push("refill", "{\"a\":2}", 2);
  TEST_ASSERT_EQUAL_STRING("alert", box.front().subtopic.c_str());
  box.pop();
  TEST_ASSERT_EQUAL_STRING("refill", box.front().subtopic.c_str());
  box.pop();
  TEST_ASSERT_TRUE(box.empty());
}

void test_full_queue_drops_measurements_first() {
  Outbox box(2);
  box.push("alert", "{}", 1);
  box.push("measure", "{}", 2);
  box.push("refill", "{}", 3);
  TEST_ASSERT_EQUAL_INT(2, (int)box.size());
  TEST_ASSERT_EQUAL_STRING("alert", box.front().subtopic.c_str());
  box.push("error", "{}", 4);  // замірів уже немає: витісняється найстаріше
  TEST_ASSERT_EQUAL_STRING("refill", box.front().subtopic.c_str());
}

void test_timestamp_is_added_once() {
  std::string p = withTimestamp("{\"a\":1}", 1800000000u);
  TEST_ASSERT_EQUAL_STRING("{\"timestamp\":1800000000,\"a\":1}", p.c_str());
  TEST_ASSERT_EQUAL_STRING(p.c_str(), withTimestamp(p, 5).c_str());
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_keeps_order);
  RUN_TEST(test_full_queue_drops_measurements_first);
  RUN_TEST(test_timestamp_is_added_once);
  return UNITY_END();
}
