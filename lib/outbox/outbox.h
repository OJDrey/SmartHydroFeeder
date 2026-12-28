// Черга повідомлень, які не вдалося надіслати без зв'язку. Зберігається в RAM.
// Чиста логіка без Arduino, перевіряється юніт-тестами на ПК.
#pragma once
#include <stddef.h>
#include <stdint.h>

#include <deque>
#include <string>

struct OutboxMessage {
  std::string subtopic;
  std::string payload;  // JSON-об'єкт
  uint32_t uptimeS;     // коли сталася подія, секунди від увімкнення
};

class Outbox {
 public:
  explicit Outbox(size_t capacity) : capacity_(capacity) {}

  // У повній черзі спершу витісняються заміри ("measure"), а не сповіщення
  void push(const std::string& subtopic, const std::string& payload, uint32_t uptimeS);

  bool empty() const { return items_.empty(); }
  size_t size() const { return items_.size(); }
  const OutboxMessage& front() const { return items_.front(); }
  void pop() { items_.pop_front(); }

 private:
  size_t capacity_;
  std::deque<OutboxMessage> items_;
};

bool hasTimestamp(const std::string& payload);

// Додає час події, якщо на момент події годинник ще не був синхронізований
std::string withTimestamp(const std::string& payload, uint32_t epoch);
