"""Telegram-бот SmartHydroFeeder.

Пересилає повідомлення пристрою з MQTT у Telegram, приймає команди власника,
зберігає всі виміри в SQLite і будує статистику споживання води (/stats).
"""
import json
import logging
import math
import os
import queue
import sys
import threading
import time
from datetime import datetime
from functools import wraps

import paho.mqtt.client as mqtt
import telebot
from telebot.apihelper import ApiTelegramException

from bot_storage import Storage, compute_stats, format_stats, period_start, render_chart

# Секрети читаються з файлу .env поруч зі скриптом (або зі змінних середовища).
# Шаблон: .env.example. Сам .env не можна нікуди викладати.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(BASE_DIR, ".env"))
except ImportError:
    pass  # python-dotenv не встановлено: беремо лише змінні середовища

TOKEN = os.environ.get("TELEGRAM_TOKEN")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")
DEVICE_ID = os.environ.get("DEVICE_ID", "device123")
MQTT_SERVER = os.environ.get("MQTT_SERVER", "broker.hivemq.com")
MQTT_USERNAME = os.environ.get("MQTT_USERNAME", "")
MQTT_PASSWORD = os.environ.get("MQTT_PASSWORD", "")
# Хмарний брокер з логіном працює через TLS (8883); відкритий — без шифрування (1883)
MQTT_TLS = os.environ.get("MQTT_TLS", "1" if MQTT_USERNAME else "0").strip().lower() in ("1", "true", "yes", "on")
MQTT_PORT = int(os.environ.get("MQTT_PORT", "8883" if MQTT_TLS else "1883"))
DB_PATH = os.environ.get("DB_PATH", os.path.join(BASE_DIR, "smarthydrofeeder.db"))

if not TOKEN or not CHAT_ID:
    raise SystemExit("Не задано TELEGRAM_TOKEN або TELEGRAM_CHAT_ID (див. .env.example)")

# Керувати пристроєм можуть лише власник (TELEGRAM_CHAT_ID) і чати з ALLOWED_CHAT_IDS (через кому)
ALLOWED_CHATS = {CHAT_ID.strip()} | {
    c.strip() for c in os.environ.get("ALLOWED_CHAT_IDS", "").split(",") if c.strip()
}

TOPIC = f"smartfeeder/{DEVICE_ID}"

# Команда, що пролежала в Telegram довше (бот був вимкнений), не виконується:
# інакше після запуску бота старий /refill несподівано увімкнув би насос
COMMAND_MAX_AGE_S = 120
# Сповіщення чекають у черзі, поки Telegram недоступний. Черга в пам'яті: перезапуск бота її очищує
OUTBOX_SIZE = 200
RETRY_MIN_S = 2
RETRY_MAX_S = 60
LATE_AFTER_S = 60  # доставлене пізніше отримує позначку з часом події
# Пристрій оновлює свій статус раз на хвилину, тому коротші розриви не турбують власника
OFFLINE_NOTIFY_S = 120
# Межі інтервалу з прошивки (config.h). Значення поза ними пристрій ігнорує без повідомлення
INTERVAL_MIN_MIN = 0.1
INTERVAL_MAX_MIN = 10080

# Консоль Windows за замовчуванням у cp1251 і не може вивести емодзі з повідомлень
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("bot")

bot = telebot.TeleBot(TOKEN)
storage = Storage(DB_PATH)

# paho-mqtt 2.x вимагає явно вказати версію API колбеків, 1.x такого параметра не має
try:
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
except AttributeError:
    client = mqtt.Client()


# ---------- Допоміжне ----------

outbox = queue.Queue(maxsize=OUTBOX_SIZE)  # (текст, час створення)


def send(text, ts=None):
    """Ставить повідомлення власнику в чергу. Потік MQTT не чекає на Telegram.

    ts — коли сталася подія: пристрій без зв'язку теж надсилає повідомлення із запізненням.
    """
    item = (text, ts or time.time())
    while True:
        try:
            outbox.put_nowait(item)
            return
        except queue.Full:
            try:
                old, _ = outbox.get_nowait()  # нові події важливіші за найстаріші
                log.error("Черга сповіщень переповнена, відкинуто: %s", old)
            except queue.Empty:
                pass


def retry_delay(error, attempt):
    """Пауза перед повторною спробою, с. None — повторювати немає сенсу."""
    if isinstance(error, ApiTelegramException):
        if error.error_code == 429:  # Telegram сам каже, скільки чекати
            return error.result_json.get("parameters", {}).get("retry_after", RETRY_MAX_S)
        if error.error_code < 500:  # неправильний токен чи chat_id, бота заблоковано
            return None
    return min(RETRY_MIN_S * 2 ** min(attempt, 10), RETRY_MAX_S)


def deliver(text, created):
    """Надсилає повідомлення, повторюючи спроби, доки Telegram не відповість. True, якщо доставлено."""
    attempt = 0
    while True:
        late = time.time() - created > LATE_AFTER_S
        try:
            bot.send_message(CHAT_ID, f"⌛ Із запізненням, подія {fmt_time(created)}\n{text}" if late else text)
            return True
        except Exception as e:  # telebot кидає різні винятки мережі та API
            delay = retry_delay(e, attempt)
            reason = str(e).replace(TOKEN, "***")  # помилки мережі містять URL запиту з токеном
        if delay is None:
            log.error("Telegram відхилив повідомлення, повтору не буде: %s", reason)
            return False
        log.warning("Не вдалося надіслати повідомлення, повтор через %s с: %s", delay, reason)
        time.sleep(delay)
        attempt += 1


def outbox_loop():
    while True:
        deliver(*outbox.get())


def publish_cmd(payload):
    """Надсилає команду пристрою. False, якщо немає зв'язку з брокером.

    QoS 0 навмисно: з QoS 1 paho зберіг би команду і виконав її пізніше, після відновлення зв'язку.
    """
    if not client.is_connected():
        return False
    return client.publish(f"{TOPIC}/cmd", json.dumps(payload)).rc == mqtt.MQTT_ERR_SUCCESS


def send_request(message, payload, text):
    """Надсилає команду пристрою і чесно відповідає, чи вона пішла.

    Застарілі команди відкидаються, крім зупинки насоса: вона безпечна і має діяти завжди.
    """
    age = time.time() - message.date
    if age > COMMAND_MAX_AGE_S and "refill_stop" not in payload:
        log.warning("Пропущено застарілу команду (%.0f с): %s", age, message.text)
        bot.reply_to(message, "⌛ Команда застаріла і не виконана. Надішліть її ще раз. "
                              "Якщо це повторюється, перевірте годинник комп'ютера з ботом")
        return
    if publish_cmd(payload):
        if device.online is False:
            text = f"⚠️ Пристрій не в мережі щонайменше з {fmt_time(device.since)}. Команда, найімовірніше, не виконається"
        bot.reply_to(message, text)
    else:
        log.warning("Команду не надіслано, немає зв'язку з MQTT: %s", payload)
        bot.reply_to(message, "❌ Немає зв'язку з MQTT-брокером. Команду НЕ надіслано, спробуйте пізніше")


class DeviceStatus:
    """Чи пристрій у мережі: retained-топік status, "offline" публікує брокер (MQTT Last Will)."""

    def __init__(self):
        self.online = None  # None — невідомо (стара прошивка не має топіка status)
        self.since = time.time()
        self.notified = False

    def update(self, online):
        if online != self.online:
            self.online = online
            self.since = time.time()

    def check(self):
        """Повідомити власника про тривалу втрату зв'язку або його відновлення."""
        if self.online is False and not self.notified and time.time() - self.since > OFFLINE_NOTIFY_S:
            self.notified = True
            send(f"📴 Пристрій не в мережі щонайменше з {fmt_time(self.since)}. Перевірте живлення і Wi-Fi")
        elif self.online and self.notified:
            self.notified = False
            send("🟢 Пристрій знову в мережі")


device = DeviceStatus()


def event_time(j):
    """Час події: від пристрою (NTP), а якщо пристрій ще не синхронізував годинник — час отримання."""
    ts = j.get("timestamp")
    return int(ts) if isinstance(ts, (int, float)) and ts > 1_700_000_000 else int(time.time())


def fmt_time(ts):
    return datetime.fromtimestamp(ts).strftime("%d.%m.%Y %H:%M")


def owner_only(handler):
    """Команди виконуються лише для дозволених чатів."""
    @wraps(handler)
    def wrapper(message):
        if str(message.chat.id) not in ALLOWED_CHATS:
            log.warning("Відхилено команду з чату %s: %s", message.chat.id, message.text)
            bot.reply_to(message, "⛔ Доступ заборонено")
            return
        handler(message)
    return wrapper


def command_arg(message):
    """Перший аргумент команди як число або None, якщо його немає чи він некоректний."""
    parts = message.text.split()
    if len(parts) < 2:
        return None
    try:
        value = float(parts[1].replace(",", "."))
    except ValueError:
        return None
    return value if math.isfinite(value) else None  # float() приймає "nan" та "inf", а JSON — ні


# ---------- Повідомлення від пристрою ----------

def format_measure_message(j):
    lines = [f"📡 Пристрій: {j.get('device_id', '?')}"]
    if j.get("dist_cm") is not None:
        lines.append(f"📏 Відстань від датчика до води: {j['dist_cm']:.1f} см")
    if j.get("height_cm") is not None:
        lines.append(f"📐 Висота пляшки: {j['height_cm']:.1f} см")
    if j.get("volume_ml") is not None:
        lines.append(f"🥤 Води в пляшці: {j['volume_ml']:.0f} мл")
    if j.get("capacity_ml") is not None:
        lines.append(f"📐 Об'єм пляшки: {j['capacity_ml']:.0f} мл")
    if j.get("level_percent") is not None:
        lines.append(f"💧 Рівень заповнення: {j['level_percent']:.1f}%")
    if j.get("low_water"):
        lines.append("⚠️ Низький рівень води!")
    lines.append(f"⏱ {fmt_time(event_time(j))}")
    return "\n".join(lines)


def format_setting_message(j):
    # Підтвердження від пристрою: що саме змінилося
    if j.get("tare") == "ok":
        return "⚖️ Тарування виконано: порожня пляшка = 0 мл"
    if "calibrated_g" in j:
        return f"⚖️ Ваги відкалібровано вантажем {j['calibrated_g']:.0f} г (коефіцієнт {j.get('scale_factor', 0):.4f})"
    if "set_height" in j:
        return f"⚙️ Висоту пляшки змінено: {j['set_height']:.0f} см"
    if "set_capacity_ml" in j:
        return f"⚙️ Об'єм пляшки змінено: {j['set_capacity_ml']:.0f} мл"
    if "interval_min" in j:
        return f"⚙️ Інтервал замірів змінено: {j['interval_min']:g} хв"
    if "auto_enabled" in j:
        return f"⚙️ Автоматичні заміри {'увімкнено' if j['auto_enabled'] else 'вимкнено'}"
    if "refill_auto" in j:
        return f"⚙️ Автодолив {'увімкнено' if j['refill_auto'] else 'вимкнено'}"
    return None


REFILL_MESSAGES = {
    "started": "💧 Долив розпочато",
    "done": "✅ Долив завершено: пляшка повна",
    "float_stop": "✅ Долив зупинено поплавком",
    "stopped": "⏹ Долив зупинено вручну",
    "already_full": "ℹ️ Долив не потрібен: пляшка повна",
    "dry_run": "🚨 Насос працює, а вода не прибуває. Перевірте резервуар! Автодолив заблоковано до /refill",
    "timeout": "🚨 Насос працював надто довго і зупинений. Автодолив заблоковано до /refill",
    "sensor_error": "🚨 Долив зупинено: помилка датчика рівня. Автодолив заблоковано до /refill",
    "stalled": "🚨 Пристрій завис під час доливу, захист вимкнув насос. Автодолив заблоковано до /refill",
}

# Тексти помилок прошивки (feeder.cpp, *_sensor.cpp). Невідомі показуються як є
ERROR_MESSAGES = {
    "HX711 not responding": "Ваги не відповідають: перевірте з'єднання HX711",
    "Bottle removed?": "Схоже, пляшку знято з ваг",
    "Overload": "Вага завелика: перевірте об'єм (/capacity) і тарування (/tare)",
    "No echo": "Ультразвуковий датчик не отримує відлуння",
    "Too close (<2cm)": "Вода або перешкода ближче ніж за 2 см від датчика",
    "Too far (>5m)": "Ультразвуковий датчик показує понад 5 м",
    "Farther than bottle bottom": "Відстань більша за висоту пляшки: пляшку чи датчик зміщено",
    "Setting value out of range": "Значення поза допустимими межами, налаштування не змінено",
    "This setting is not used by the installed sensor": "Встановлений датчик не використовує це налаштування",
    "Stop the refill first": "Спершу зупиніть долив: /stop",
    "Tare failed (not supported or sensor not responding)": "Тарування не вдалося: ваги не відповідають або не встановлені",
    "Calibration failed (tare first, then put a known weight)": "Калібрування не вдалося: спершу /tare, потім поставте вантаж",
    "Restarted after failure, auto refill locked": "Пристрій перезапустився після збою. Автодолив заблоковано до /refill",
}


SUBTOPICS = ("measure", "alert", "error", "setting", "refill")


def on_connect(client, userdata, flags, rc, properties=None):  # сигнатура підходить і для paho 1.x, і для 2.x
    failed = rc.is_failure if hasattr(rc, "is_failure") else rc != 0  # paho 2.x: ReasonCode, 1.x: int
    if failed:
        # Найчастіше: неправильний логін/пароль або облікові дані без дозволу на топіки
        log.error("MQTT відмовив у підключенні: %s", rc)
        return
    log.info("MQTT connected: %s", rc)
    # Старі версії прошивки і бота публікували retained-повідомлення, і брокер досі віддає їх
    # кожному новому підписнику. Порожнє retained-повідомлення видаляє збережену копію.
    for sub in SUBTOPICS + ("bot",):
        client.publish(f"{TOPIC}/{sub}", b"", retain=True)
    for sub in SUBTOPICS:
        client.subscribe(f"{TOPIC}/{sub}")
    # Окремо від SUBTOPICS: retained-копію статусу стирати не можна, це поточний стан
    client.subscribe(f"{TOPIC}/status")


def on_connect_fail(client, userdata):
    # paho повторює спроби сам; без цього запису неправильна адреса чи збій TLS лишилися б непомітними
    log.error("Не вдалося підключитися до MQTT %s:%d, повторюю", MQTT_SERVER, MQTT_PORT)


def store(save, *args):
    """Запис у базу. Її збій не повинен завадити сповіщенню дійти до власника."""
    try:
        save(*args)
    except Exception:
        log.exception("Не вдалося записати в базу")


def on_message(client, userdata, msg):
    kind = msg.topic.rsplit("/", 1)[-1]
    # Retained-повідомлення — це збережена брокером стара копія, а не нова подія (крім статусу)
    if not msg.payload or (msg.retain and kind != "status"):
        return
    try:
        payload = msg.payload.decode("utf-8")
        j = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError):
        log.warning("Некоректне повідомлення в %s: %r", msg.topic, msg.payload[:200])
        return
    if not isinstance(j, dict):
        return
    if kind == "status":
        device.update(bool(j.get("online")))
        return
    log.info("MQTT %s %s", msg.topic, payload)
    device.update(True)

    device_id = j.get("device_id", DEVICE_ID)

    try:
        ts = event_time(j)
        if kind == "measure":
            store(storage.add_measurement, ts, device_id, j.get("source"), j.get("volume_ml"),
                  j.get("level_percent"), j.get("dist_cm"))
            # Автоматичні заміри лише зберігаються, щоб не засипати чат повідомленнями
            if j.get("source") != "auto":
                send(format_measure_message(j), ts)

        elif kind == "alert":
            store(storage.add_event, ts, device_id, "alert", j.get("triggered_by"))
            title = "🚨 Автоматичний замір: низький рівень води!" if j.get("triggered_by") == "auto" else "🚨 Тривога"
            send(title + "\n" + format_measure_message(j), ts)

        elif kind == "refill":
            event = j.get("event", "?")
            store(storage.add_event, ts, device_id, "refill", event)
            text = REFILL_MESSAGES.get(event, f"Долив: {event}")
            if j.get("level_percent") is not None:
                text += f"\n💧 Рівень: {j['level_percent']:.1f}%"
            send(text, ts)

        elif kind == "setting":
            text = format_setting_message(j)
            if text:
                send(text, ts)

        elif kind == "error":
            err = j.get("error", "Unknown error")
            store(storage.add_event, ts, device_id, "error", err)
            send(f"❗️ Помилка пристрою {device_id}:\n{ERROR_MESSAGES.get(err, err)}\n⏱ {fmt_time(ts)}", ts)
    except Exception:
        # Збій обробки одного повідомлення не повинен зупиняти отримання наступних
        log.exception("Помилка обробки повідомлення %s", msg.topic)


def heartbeat_loop():
    while True:
        payload = json.dumps({"bot": "online", "timestamp": int(time.time())})
        # Не retained: інакше пристрій отримував би "бот онлайн" від брокера навіть коли бот вимкнений
        result = client.publish(f"{TOPIC}/bot", payload)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            log.warning("Heartbeat не надіслано, rc=%s", result.rc)
        device.check()
        time.sleep(10)


def start_mqtt():
    client.on_connect = on_connect
    client.on_connect_fail = on_connect_fail
    client.on_message = on_message
    if MQTT_USERNAME:
        client.username_pw_set(MQTT_USERNAME, MQTT_PASSWORD)
    if MQTT_TLS:
        # Сертифікат брокера перевіряється за системним сховищем кореневих сертифікатів
        client.tls_set()
    log.info("MQTT %s:%d (%s)", MQTT_SERVER, MQTT_PORT, "TLS" if MQTT_TLS else "без шифрування")
    # На відміну від connect(), недоступний під час запуску брокер не зупиняє бота
    client.connect_async(MQTT_SERVER, MQTT_PORT, 60)
    client.loop_start()


# ---------- Команди ----------

HELP = """Команди SmartHydroFeeder:
/measure — виміряти рівень зараз
/stats — споживання за тиждень, /stats day — за добу
/refill — долити зараз, /stop — зупинити насос
/refillon, /refilloff — автодолив (/refilloff зупиняє і поточний долив)
/autoon, /autooff — автоматичні заміри
/interval 10 — інтервал замірів, хв
/capacity 80 — об'єм пляшки, мл (ваги)
/setheight 20 — висота пляшки, см (ультразвук)
/tare, /calibrate 200 — налаштування ваг"""


@bot.message_handler(commands=["start", "help"])
@owner_only
def help_cmd(message):
    bot.reply_to(message, HELP)


@bot.message_handler(commands=["measure"])
@owner_only
def measure(message):
    send_request(message, {"measure": True}, "Запит на вимірювання надіслано")


@bot.message_handler(commands=["stats"])
@owner_only
def stats_cmd(message):
    period = "day" if "day" in message.text.lower() or "доб" in message.text.lower() else "week"
    now = datetime.now()
    rows = storage.measurements(DEVICE_ID, period_start(period, now).timestamp())
    stats = compute_stats(rows, period, now)
    text = format_stats(stats)
    chart = render_chart(stats) if stats.samples >= 2 else None
    if chart:
        bot.send_photo(message.chat.id, chart, caption=text)
    else:
        bot.reply_to(message, text)


@bot.message_handler(commands=["setheight"])
@owner_only
def set_height(message):
    h = command_arg(message)
    if h is None:
        bot.reply_to(message, "Використання: /setheight 20.0")
        return
    send_request(message, {"set_height": h}, f"Запит надіслано: висота {h} см")


@bot.message_handler(commands=["autoon"])
@owner_only
def auto_on(message):
    send_request(message, {"auto_enabled": True}, "Запит надіслано: увімкнути автоматичні вимірювання")


@bot.message_handler(commands=["autooff"])
@owner_only
def auto_off(message):
    send_request(message, {"auto_enabled": False}, "Запит надіслано: вимкнути автоматичні вимірювання")


@bot.message_handler(commands=["interval"])
@owner_only
def interval_cmd(message):
    m = command_arg(message)
    if m is None or not INTERVAL_MIN_MIN <= m <= INTERVAL_MAX_MIN:
        bot.reply_to(message, f"Використання: /interval 10  (в хвилинах, від {INTERVAL_MIN_MIN} до {INTERVAL_MAX_MIN})")
        return
    send_request(message, {"set_interval_min": m}, f"Запит надіслано: інтервал {m} хв")


@bot.message_handler(commands=["capacity"])
@owner_only
def capacity_cmd(message):
    ml = command_arg(message)
    if ml is None:
        bot.reply_to(message, "Використання: /capacity 80  (в мілілітрах)")
        return
    send_request(message, {"set_capacity_ml": ml}, f"Запит надіслано: об'єм пляшки {ml:.0f} мл")


@bot.message_handler(commands=["tare"])
@owner_only
def tare_cmd(message):
    send_request(message, {"tare": True}, "Запит на тарування надіслано. На вагах має стояти ПОРОЖНЯ пляшка")


@bot.message_handler(commands=["calibrate"])
@owner_only
def calibrate_cmd(message):
    g = command_arg(message)
    if g is None:
        bot.reply_to(message, "Використання: /calibrate 200  (вага вантажу в грамах; спершу /tare)")
        return
    send_request(message, {"calibrate_g": g}, f"Запит на калібрування надіслано: вантаж {g:.0f} г")


@bot.message_handler(commands=["refill"])
@owner_only
def refill_cmd(message):
    send_request(message, {"refill": True}, "Запит на долив надіслано")


@bot.message_handler(commands=["stop"])
@owner_only
def stop_cmd(message):
    send_request(message, {"refill_stop": True}, "Запит на зупинку насоса надіслано")


@bot.message_handler(commands=["refillon"])
@owner_only
def refill_on(message):
    send_request(message, {"refill_auto": True}, "Запит надіслано: увімкнути автодолив")


@bot.message_handler(commands=["refilloff"])
@owner_only
def refill_off(message):
    send_request(message, {"refill_auto": False}, "Запит надіслано: вимкнути автодолив")


def main():
    start_mqtt()
    threading.Thread(target=heartbeat_loop, daemon=True).start()
    threading.Thread(target=outbox_loop, daemon=True).start()
    log.info("Telegram bot running, база даних: %s", DB_PATH)
    # infinity_polling сам перепідключається після збоїв мережі, на відміну від polling()
    bot.infinity_polling(timeout=20, long_polling_timeout=20)


if __name__ == "__main__":
    main()
