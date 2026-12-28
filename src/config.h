// Піни та константи пристрою. Усі "магічні числа" прошивки зібрані тут.
#pragma once
#include <Arduino.h>
#include <time.h>

// Облікові дані брокера (див. secrets.example.h). Файла немає — працюємо з відкритим брокером.
#if __has_include("secrets.h")
#include "secrets.h"
#endif

namespace Pins {
constexpr uint8_t TRIG = 32;    // HC-SR04 TRIG
constexpr uint8_t ECHO = 35;    // HC-SR04 ECHO (через дільник 1 кОм / 2 кОм)
constexpr uint8_t BUTTON = 25;  // кнопка на GND, INPUT_PULLUP
constexpr uint8_t LED = 2;      // вбудований світлодіод
constexpr uint8_t SDA = 26;     // OLED I2C
constexpr uint8_t SCL = 27;
constexpr uint8_t HX711_DT = 19;   // тензодатчик
constexpr uint8_t HX711_SCK = 23;
constexpr uint8_t PUMP = 33;       // затвор MOSFET IRLZ44N (з резистором 10 кОм на GND)
constexpr uint8_t FLOAT_SW = 34;   // поплавок (розмикальний) на GND; GPIO34 без внутрішньої підтяжки, потрібна 10 кОм на 3V3
constexpr uint8_t BUZZER = 4;      // активний зумер
}  // namespace Pins

namespace Config {
// Мережа
constexpr const char* DEVICE_ID = "device123";
constexpr const char* AP_NAME = "SmartHydroFeeder";
#ifdef SECRET_MQTT_HOST
// Хмарний брокер: TLS (порт 8883) і вхід за логіном і паролем
constexpr const char* MQTT_SERVER = SECRET_MQTT_HOST;
constexpr uint16_t MQTT_PORT = SECRET_MQTT_PORT;
constexpr bool MQTT_USE_TLS = true;
constexpr const char* MQTT_USER = SECRET_MQTT_USER;
constexpr const char* MQTT_PASS = SECRET_MQTT_PASS;
#else
// Відкритий публічний брокер (лише для розробки): без шифрування і пароля
constexpr const char* MQTT_SERVER = "broker.hivemq.com";
constexpr uint16_t MQTT_PORT = 1883;
constexpr bool MQTT_USE_TLS = false;
constexpr const char* MQTT_USER = "";
constexpr const char* MQTT_PASS = "";
#endif
constexpr const char* TOPIC_ROOT = "smartfeeder";  // топіки: smartfeeder/<DEVICE_ID>/<subtopic>
constexpr unsigned long WIFI_RETRY_MS = 30000;
constexpr unsigned long MQTT_RETRY_MS = 5000;
constexpr uint32_t NET_TIMEOUT_S = 10;             // TCP і TLS-рукостискання (стандартно 30 і 120 с)
constexpr uint16_t MQTT_SOCKET_TIMEOUT_S = 5;
constexpr unsigned long STATUS_REPUBLISH_MS = 60000;  // повтор retained-статусу "online"
constexpr unsigned long NTP_WAIT_MS = 15000;       // скільки черга чекає на час після підключення
constexpr size_t OUTBOX_SIZE = 48;                 // повідомлень у черзі без зв'язку (~8 год замірів)
constexpr uint32_t LOOP_WATCHDOG_S = 60;           // довше за найгірше з'єднання: DNS + TCP + TLS + MQTT
constexpr unsigned long PORTAL_TIMEOUT_S = 180;
constexpr const char* NTP_SERVER_1 = "pool.ntp.org";
constexpr const char* NTP_SERVER_2 = "time.google.com";
constexpr time_t MIN_VALID_EPOCH = 1700000000;  // до синхронізації ESP32 показує 1970 рік

// Дисплей SSD1306
constexpr uint8_t SCREEN_WIDTH = 128;
constexpr uint8_t SCREEN_HEIGHT = 64;
constexpr uint8_t OLED_ADDR = 0x3C;
constexpr unsigned long DATA_SCREEN_MS = 5000;
constexpr unsigned long SETTINGS_SCREEN_MS = 10000;
constexpr unsigned long SETTINGS_SCREEN_AFTER_MQTT_MS = 5000;
constexpr unsigned long ERROR_SCREEN_MS = 10000;

// Кнопка
constexpr unsigned long DEBOUNCE_MS = 50;
constexpr unsigned long LONG_PRESS_MS = 1500;
constexpr unsigned long DOUBLE_CLICK_MS = 400;
constexpr unsigned long WIFI_RESET_HOLD_MS = 3000;

// Налаштування за замовчуванням і допустимі межі
constexpr float DEFAULT_HEIGHT_CM = 18.0f;
constexpr unsigned long DEFAULT_INTERVAL_MS = 10UL * 60UL * 1000UL;
constexpr bool DEFAULT_AUTO_ENABLED = true;
constexpr float HEIGHT_MIN_CM = 5.0f;  // нижче HC-SR04 не бачить різниці через мертву зону 2 см
constexpr float HEIGHT_MAX_CM = 200.0f;
constexpr float INTERVAL_MIN_MIN = 0.1f;
constexpr float INTERVAL_MAX_MIN = 10080.0f;  // тиждень

// Логіка поїлки
constexpr float LOW_WATER_PERCENT = 20.0f;
constexpr float LOW_WATER_HYSTERESIS = 5.0f;  // нове сповіщення лише після підйому вище 25 %
constexpr unsigned long BOT_TIMEOUT_MS = 120000;     // без heartbeat довше: на екрані "Bot:--"
constexpr unsigned long STATUS_LOG_MS = 5000;

// Ультразвуковий датчик
constexpr unsigned long ULTRASONIC_TIMEOUT_US = 30000;
constexpr float ULTRASONIC_MIN_CM = 2.0f;
constexpr float ULTRASONIC_MAX_CM = 500.0f;
constexpr float ULTRASONIC_HEIGHT_MARGIN_CM = 2.0f;  // відстань більша за висоту на стільки: датчик зміщено
constexpr float ULTRASONIC_FULL_GAP_CM = 2.5f;       // ціль доливу тримаємо поза мертвою зоною

// Автодолив. Час роботи залежить від продуктивності насоса: уточнити на реальному залізі
constexpr bool DEFAULT_REFILL_AUTO = false;           // з міркувань безпеки вмикається командою /refillon
constexpr float REFILL_START_PERCENT = 20.0f;
constexpr float REFILL_TARGET_PERCENT = 90.0f;
constexpr unsigned long REFILL_MAX_RUN_MS = 5UL * 60UL * 1000UL;
constexpr unsigned long REFILL_DRY_CHECK_MS = 10000;
constexpr float REFILL_MIN_RISE_PERCENT = 1.0f;       // за 10 с рівень має зрости хоча б на 1 %
constexpr unsigned long REFILL_COOLDOWN_MS = 10UL * 60UL * 1000UL;
constexpr unsigned long REFILL_CHECK_MS = 10UL * 60UL * 1000UL;  // перевірка рівня для автодоливу
constexpr unsigned long PUMP_GUARD_PERIOD_MS = 10;     // задача захисту насоса
constexpr unsigned long PUMP_STALL_MS = 3000;          // loop() мовчить довше: насос вимикається
constexpr unsigned long PUMP_CONFIRM_MS = 30;          // антибрязкіт поплавка і кнопки
constexpr unsigned long REFILL_POLL_MS = 500;          // як часто міряти рівень під час доливу
constexpr int FLOAT_ACTIVE_LEVEL = HIGH;              // поплавок ZP2508 розмикальний: вода вгорі -> контакт
                                                      // розімкнений, R3 тягне до 3V3. Обрив дроту теж = "повно",
                                                      // тож насос зупиниться, а не переллє

// Ваги (HX711)
constexpr float DEFAULT_CAPACITY_ML = 80.0f;
constexpr float CAPACITY_MIN_ML = 50.0f;
constexpr float CAPACITY_MAX_ML = 2000.0f;
constexpr float CAPACITY_STEP_ML = 10.0f;
constexpr uint8_t SCALE_SAMPLES = 5;                  // ~0,5 с при 10 вимірах/с
constexpr unsigned long SCALE_READY_TIMEOUT_MS = 1000;
constexpr unsigned long SCALE_SAMPLE_TIMEOUT_MS = 250;  // між вимірами в одній серії (~100 мс при 10/с)
constexpr long SCALE_RAW_MAX = 8388607;               // межа 24-бітного АЦП: обрив або перевантаження
constexpr float SCALE_REMOVED_G = 10.0f;              // нижче -10 г: пляшку зняли. Має бути менше за
                                                      // вагу порожньої пляшки, інакше насос увімкнеться без неї
#ifdef WOKWI_SIM
// HX711 у Wokwi (тип "5kg") видає 0..2100 на 0..5 кг, тобто 0,42 відліку на грам
constexpr float DEFAULT_SCALE_FACTOR = 0.42f;
#else
// Орієнтовне значення; реальні ваги обов'язково калібрувати командою /calibrate
constexpr float DEFAULT_SCALE_FACTOR = 420.0f;
#endif
}  // namespace Config
