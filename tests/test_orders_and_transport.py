"""Order persistence (SQLite) and the offline-testable transport parts."""

import tempfile
import unittest
from pathlib import Path

from app.catalog import default_catalog_path, load_catalog
from app.engine import Reply
from app.orders import Order, OrderStore
from app.telegram_transport import (
    MissingTokenError,
    TelegramBot,
    build_send_payload,
    parse_update,
    token_from_env,
)


def sample_order(**overrides) -> Order:
    data = dict(
        product_id="earbuds-01",
        product_name="هندزفری بی‌سیم بلوتوثی",
        price_toman=1450000,
        customer_name="محمد هادی غلامی",
        phone="09123456789",
        address="تهران، خیابان ولیعصر، پلاک ۱۲۳",
        chat_id="42",
    )
    data.update(overrides)
    return Order(**data)


class OrderStoreTests(unittest.TestCase):
    def test_save_and_read_back_from_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "orders.db"
            with OrderStore(db_path) as store:
                saved = store.save(sample_order())
                self.assertIsNotNone(saved.id)
                self.assertTrue(saved.created_at)
            # Reopening the same file must see the order (real persistence).
            with OrderStore(db_path) as store:
                self.assertEqual(store.count(), 1)
                fetched = store.get(saved.id)
                self.assertIsNotNone(fetched)
                self.assertEqual(fetched.customer_name, "محمد هادی غلامی")
                self.assertEqual(fetched.price_toman, 1450000)
                self.assertEqual(fetched.status, "ثبت‌شده")
                self.assertEqual(fetched.chat_id, "42")

    def test_list_orders_newest_first_and_missing_id(self):
        with OrderStore(":memory:") as store:
            first = store.save(sample_order(customer_name="مشتری اول"))
            second = store.save(sample_order(customer_name="مشتری دوم"))
            listed = store.list_orders()
            self.assertEqual([o.id for o in listed], [second.id, first.id])
            self.assertIsNone(store.get(999999))


class TransportTests(unittest.TestCase):
    """No network: a fake http_post records calls instead of sending."""

    def test_missing_token_raises_before_any_network(self):
        with self.assertRaises(MissingTokenError):
            token_from_env({})
        with self.assertRaises(MissingTokenError):
            token_from_env({"TELEGRAM_BOT_TOKEN": "   "})
        catalog = load_catalog(default_catalog_path())
        with self.assertRaises(MissingTokenError):
            TelegramBot("", catalog)

    def test_build_send_payload_with_keyboard(self):
        payload = build_send_payload("42", Reply("سلام", ("گزینه ۱", "گزینه ۲")))
        self.assertEqual(payload["chat_id"], "42")
        self.assertEqual(payload["text"], "سلام")
        keyboard = payload["reply_markup"]["keyboard"]
        self.assertEqual(keyboard, [[{"text": "گزینه ۱"}], [{"text": "گزینه ۲"}]])

    def test_build_send_payload_without_options_has_no_keyboard(self):
        payload = build_send_payload("42", Reply("سلام"))
        self.assertNotIn("reply_markup", payload)

    def test_parse_update(self):
        update = {"update_id": 1,
                  "message": {"chat": {"id": 42}, "text": "/start"}}
        self.assertEqual(parse_update(update), ("42", "/start"))
        # Non-text updates are ignored, not crashed on.
        self.assertIsNone(parse_update(
            {"update_id": 2, "message": {"chat": {"id": 42},
                                         "photo": [{"file_id": "x"}]}}))
        self.assertIsNone(parse_update({"update_id": 3}))

    def test_handle_update_uses_engine_and_fake_http(self):
        calls = []

        def fake_post(url, payload):
            calls.append((url, payload))
            return {"ok": True, "result": True}

        bot = TelegramBot("TEST-TOKEN-NOT-REAL",
                          load_catalog(default_catalog_path()),
                          OrderStore(":memory:"), http_post=fake_post)
        sent = bot.handle_update(
            {"update_id": 1,
             "message": {"chat": {"id": 7}, "text": "/start"}})
        self.assertEqual(len(sent), 1)
        self.assertEqual(len(calls), 1)
        url, payload = calls[0]
        self.assertTrue(url.endswith("/sendMessage"))
        self.assertEqual(payload["chat_id"], "7")
        self.assertIn("خوش آمدید", payload["text"])

    def test_poll_once_advances_offset(self):
        calls = []

        def fake_post(url, payload):
            calls.append((url, payload))
            if url.endswith("/getUpdates"):
                return {"ok": True, "result": [
                    {"update_id": 10,
                     "message": {"chat": {"id": 7}, "text": "/start"}}]}
            return {"ok": True, "result": True}

        bot = TelegramBot("TEST-TOKEN-NOT-REAL",
                          load_catalog(default_catalog_path()),
                          OrderStore(":memory:"), http_post=fake_post)
        self.assertEqual(bot.poll_once(timeout=0), 1)
        bot.poll_once(timeout=0)
        get_updates_payloads = [p for u, p in calls if u.endswith("/getUpdates")]
        self.assertEqual(get_updates_payloads[1]["offset"], 11)


if __name__ == "__main__":
    unittest.main()
