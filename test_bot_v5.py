"""Юніт-тести бота без мережі: Telegram і MQTT підмінено. Запуск: py -m unittest test_bot_v5"""
import json
import logging
import os
import queue
import re
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

# Тестові значення мають пріоритет над .env: load_dotenv не перезаписує вже задані змінні
os.environ.update(
    TELEGRAM_TOKEN="1:TEST", TELEGRAM_CHAT_ID="1", ALLOWED_CHAT_IDS="", DEVICE_ID="test", DB_PATH=":memory:",
    MQTT_SERVER="127.0.0.1", MQTT_PORT="1", MQTT_USERNAME="", MQTT_PASSWORD="", MQTT_TLS="0",
)
import bot_v5  # noqa: E402

COMMANDS = {
    "/measure": bot_v5.measure, "/stop": bot_v5.stop_cmd, "/refill": bot_v5.refill_cmd,
    "/refillon": bot_v5.refill_on, "/refilloff": bot_v5.refill_off, "/autoon": bot_v5.auto_on,
    "/autooff": bot_v5.auto_off, "/tare": bot_v5.tare_cmd, "/interval 10": bot_v5.interval_cmd,
    "/capacity 80": bot_v5.capacity_cmd, "/setheight 20": bot_v5.set_height, "/calibrate 200": bot_v5.calibrate_cmd,
}


def message(text, chat=1, age=0):
    return SimpleNamespace(text=text, date=int(time.time()) - age, chat=SimpleNamespace(id=chat))


def mqtt_message(kind, payload):
    return SimpleNamespace(topic=f"smartfeeder/test/{kind}", payload=payload.encode(), retain=False)


class BotTest(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        for name in ("bot", "client", "storage"):
            patcher = patch.object(bot_v5, name, MagicMock())
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)
        for target, name, value in ((bot_v5, "outbox", queue.Queue(maxsize=3)), (bot_v5.time, "sleep", MagicMock())):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(bot_v5, "device", bot_v5.DeviceStatus())
        self.device = patcher.start()
        self.addCleanup(patcher.stop)
        self.client.is_connected.return_value = True
        self.client.publish.return_value.rc = 0

    def reply(self):
        self.bot.reply_to.assert_called_once()
        return self.bot.reply_to.call_args.args[1]

    def test_commands_are_published(self):
        for text, handler in COMMANDS.items():
            with self.subTest(text):
                self.bot.reset_mock()
                self.client.publish.reset_mock()
                handler(message(text))
                self.assertEqual(self.client.publish.call_args.args[0], "smartfeeder/test/cmd")
                self.assertNotIn("НЕ надіслано", self.reply())

    def test_offline_is_reported(self):
        self.client.is_connected.return_value = False
        for text, handler in COMMANDS.items():
            with self.subTest(text):
                self.bot.reset_mock()
                handler(message(text))
                self.assertIn("НЕ надіслано", self.reply())
        self.client.publish.assert_not_called()

    def test_stale_command_is_not_executed(self):
        bot_v5.refill_cmd(message("/refill", age=3600))
        self.client.publish.assert_not_called()
        self.assertIn("застаріла", self.reply())

    def test_stale_stop_and_help_still_work(self):
        bot_v5.stop_cmd(message("/stop", age=3600))
        self.assertEqual(json.loads(self.client.publish.call_args.args[1]), {"refill_stop": True})
        self.bot.reset_mock()
        bot_v5.help_cmd(message("/help", age=3600))
        self.assertEqual(self.reply(), bot_v5.HELP)

    def test_stranger_is_rejected(self):
        bot_v5.refill_cmd(message("/refill", chat=2))
        self.client.publish.assert_not_called()

    def test_bad_numbers_are_not_sent(self):
        for text, handler in (("/capacity nan", bot_v5.capacity_cmd), ("/setheight inf", bot_v5.set_height),
                              ("/interval 0", bot_v5.interval_cmd), ("/interval 99999", bot_v5.interval_cmd),
                              ("/calibrate abc", bot_v5.calibrate_cmd)):
            with self.subTest(text):
                self.bot.reset_mock()
                handler(message(text))
                self.assertIn("Використання", self.reply())
        self.client.publish.assert_not_called()

    def test_infinite_timestamp_does_not_escape(self):
        bot_v5.on_message(None, None, mqtt_message("measure", '{"timestamp": Infinity}'))

    def test_alert_is_sent_even_if_database_fails(self):
        self.storage.add_event.side_effect = OSError("disk full")
        bot_v5.on_message(None, None, mqtt_message("refill", json.dumps({"event": "dry_run"})))
        self.assertIn("вода не прибуває", bot_v5.outbox.get_nowait()[0])

    def test_auto_measurement_is_stored_silently(self):
        bot_v5.on_message(None, None, mqtt_message("measure", json.dumps({"source": "auto", "volume_ml": 60})))
        self.storage.add_measurement.assert_called_once()
        self.assertTrue(bot_v5.outbox.empty())

    def test_offline_device_is_reported_once(self):
        offline = mqtt_message("status", '{"online": false}')
        offline.retain = True  # саме так статус приходить одразу після підписки
        bot_v5.on_message(None, None, offline)
        self.device.check()
        self.assertTrue(bot_v5.outbox.empty())  # короткий розрив
        self.device.since -= 600
        self.device.check()
        self.device.check()
        self.assertIn("не в мережі", bot_v5.outbox.get_nowait()[0])
        self.assertTrue(bot_v5.outbox.empty())
        bot_v5.stop_cmd(message("/stop"))
        self.assertIn("не в мережі", self.reply())
        self.client.publish.assert_called_once()  # команду все одно надіслано
        bot_v5.on_message(None, None, mqtt_message("status", '{"online": true}'))
        self.device.check()
        self.assertIn("знову в мережі", bot_v5.outbox.get_nowait()[0])

    def test_status_is_not_wiped_on_connect(self):
        bot_v5.on_connect(self.client, None, None, 0)
        self.assertNotIn("smartfeeder/test/status", [c.args[0] for c in self.client.publish.call_args_list])
        self.client.subscribe.assert_any_call("smartfeeder/test/status")

    def test_setting_confirmations(self):
        for payload, expected in (({"interval_min": 0.5}, "0.5 хв"), ({"auto_enabled": False}, "вимкнено"),
                                  ({"refill_auto": True}, "Автодолив увімкнено"), ({"set_capacity_ml": 80}, "80 мл")):
            bot_v5.on_message(None, None, mqtt_message("setting", json.dumps(payload)))
            self.assertIn(expected, bot_v5.outbox.get_nowait()[0])

    def test_firmware_texts_are_translated(self):
        # Тексти в прошивці й боті мають збігатися
        src = Path(bot_v5.BASE_DIR, "src")
        code = "".join((src / f).read_text(encoding="utf-8")
                       for f in ("feeder.cpp", "scale_sensor.cpp", "ultrasonic_sensor.cpp"))
        errors = set(re.findall(r'(?:publishError\(|r\.error = )"([^"]+)"', code))
        self.assertEqual(errors, set(bot_v5.ERROR_MESSAGES))
        events = set(re.findall(r'case RefillEvent::\w+: return "(\w+)"', code))
        self.assertEqual(events, set(bot_v5.REFILL_MESSAGES))

    def test_delayed_device_event_keeps_its_time(self):
        ts = int(time.time()) - 3600
        bot_v5.on_message(None, None, mqtt_message("refill", json.dumps({"event": "done", "timestamp": ts})))
        self.assertEqual(bot_v5.outbox.get_nowait()[1], ts)

    @staticmethod
    def api_error(code, **extra):
        return bot_v5.ApiTelegramException("sendMessage", None, {"error_code": code, "description": "x", **extra})

    def test_delivery_is_retried(self):
        self.bot.send_message.side_effect = [ConnectionError("down"), self.api_error(502), None]
        self.assertTrue(bot_v5.deliver("alarm", time.time()))
        self.assertEqual([c.args[0] for c in bot_v5.time.sleep.call_args_list], [2, 4])

    def test_retry_delay(self):
        self.assertEqual(bot_v5.retry_delay(ConnectionError(), 50), bot_v5.RETRY_MAX_S)
        self.assertEqual(bot_v5.retry_delay(self.api_error(429, parameters={"retry_after": 7}), 0), 7)

    def test_rejected_message_is_not_retried(self):
        self.bot.send_message.side_effect = self.api_error(403)
        self.assertFalse(bot_v5.deliver("alarm", time.time()))
        self.bot.send_message.assert_called_once()

    def test_late_message_is_marked(self):
        bot_v5.deliver("alarm", time.time() - 600)
        self.assertRegex(self.bot.send_message.call_args.args[1], r"(?s)запізненням.*alarm")

    def test_full_queue_drops_oldest(self):
        for text in "abcd":
            bot_v5.send(text)
        self.assertEqual([bot_v5.outbox.get_nowait()[0] for _ in range(3)], ["b", "c", "d"])

    def test_token_is_not_logged(self):
        logging.disable(logging.NOTSET)
        self.bot.send_message.side_effect = [ConnectionError(f"/bot{bot_v5.TOKEN}/sendMessage"), None]
        with self.assertLogs("bot", "WARNING") as logs:
            bot_v5.deliver("alarm", time.time())
        self.assertNotIn(bot_v5.TOKEN, "".join(logs.output))


if __name__ == "__main__":
    unittest.main()
