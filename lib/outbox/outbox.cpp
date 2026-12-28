#include "outbox.h"

void Outbox::push(const std::string& subtopic, const std::string& payload, uint32_t uptimeS) {
  if (items_.size() >= capacity_) {
    std::deque<OutboxMessage>::iterator victim = items_.begin();
    while (victim != items_.end() && victim->subtopic != "measure") ++victim;
    items_.erase(victim != items_.end() ? victim : items_.begin());
  }
  items_.push_back(OutboxMessage{subtopic, payload, uptimeS});
}

bool hasTimestamp(const std::string& payload) { return payload.find("\"timestamp\":") != std::string::npos; }

std::string withTimestamp(const std::string& payload, uint32_t epoch) {
  if (hasTimestamp(payload) || payload.size() < 3 || payload[0] != '{') return payload;
  return "{\"timestamp\":" + std::to_string(epoch) + "," + payload.substr(1);
}
