"""Conversation-engine flows: browsing, FAQ, order form, validation."""

import unittest

from app.catalog import default_catalog_path, load_catalog
from app.engine import (
    BTN_CATEGORIES,
    BTN_CONFIRM,
    BTN_FAQ,
    BTN_ORDER,
    ConversationEngine,
    SessionManager,
    State,
    validate_address,
    validate_name,
    validate_phone,
)
from app.orders import OrderStore


def make_engine(store=None):
    return ConversationEngine(
        load_catalog(default_catalog_path()), order_store=store, chat_id="test")


def go_to_product(engine, category="هدفون و هندزفری",
                  product="هندزفری بی‌سیم بلوتوثی"):
    engine.handle("/start")
    engine.handle(BTN_CATEGORIES)
    engine.handle(category)
    return engine.handle(product)


class ValidationTests(unittest.TestCase):
    def test_valid_phones_are_normalized(self):
        self.assertEqual(validate_phone("09123456789"), "09123456789")
        self.assertEqual(validate_phone("۰۹۱۲۳۴۵۶۷۸۹"), "09123456789")
        self.assertEqual(validate_phone("+98 912 345 6789"), "09123456789")
        self.assertEqual(validate_phone("00989123456789"), "09123456789")
        self.assertEqual(validate_phone("989123456789"), "09123456789")
        self.assertEqual(validate_phone("0912-345-6789"), "09123456789")

    def test_invalid_phones_rejected(self):
        for bad in ("", "123", "0912345678", "091234567890",
                    "02112345678", "abcdefghijk", "9123456789"):
            self.assertIsNone(validate_phone(bad), msg=bad)

    def test_name_validation(self):
        self.assertEqual(validate_name("  علی   رضایی "), "علی رضایی")
        self.assertIsNone(validate_name("ع"))  # too short to be a name
        self.assertIsNone(validate_name("12345"))
        self.assertIsNone(validate_name(""))

    def test_address_validation(self):
        self.assertIsNotNone(validate_address("تهران، خیابان ولیعصر، پلاک ۱"))
        self.assertIsNone(validate_address("تهران"))
        self.assertIsNone(validate_address(""))


class BrowsingFlowTests(unittest.TestCase):
    def test_start_shows_main_menu(self):
        engine = make_engine()
        replies = engine.handle("/start")
        self.assertEqual(engine.state, State.IDLE)
        self.assertIn(BTN_CATEGORIES, replies[0].options)
        self.assertIn(BTN_FAQ, replies[0].options)

    def test_browse_by_name_to_product_detail(self):
        engine = make_engine()
        replies = go_to_product(engine)
        self.assertEqual(engine.state, State.PRODUCT_DETAIL)
        self.assertIn("۱٬۴۵۰٬۰۰۰ تومان", replies[0].text)
        self.assertIn(BTN_ORDER, replies[0].options)

    def test_browse_by_numbers(self):
        engine = make_engine()
        engine.handle("/start")
        engine.handle(BTN_CATEGORIES)
        replies = engine.handle("۳")  # third category, Persian digit
        self.assertEqual(engine.state, State.PRODUCTS)
        replies = engine.handle("1")
        self.assertEqual(engine.state, State.PRODUCT_DETAIL)
        self.assertIn("هندزفری", replies[0].text)

    def test_out_of_stock_product_cannot_be_ordered(self):
        engine = make_engine()
        replies = go_to_product(engine, category="شارژر و کابل",
                                product="پاوربانک ۱۰۰۰۰ میلی‌آمپر")
        self.assertIn("ناموجود", replies[0].text)
        self.assertNotIn(BTN_ORDER, replies[0].options)
        replies = engine.handle(BTN_ORDER)
        self.assertIn("ناموجود", replies[0].text)
        self.assertEqual(engine.state, State.PRODUCT_DETAIL)

    def test_back_navigation(self):
        engine = make_engine()
        go_to_product(engine)
        engine.handle("بازگشت")
        self.assertEqual(engine.state, State.PRODUCTS)
        engine.handle("بازگشت")
        self.assertEqual(engine.state, State.CATEGORIES)

    def test_unknown_input_does_not_crash_or_change_state(self):
        engine = make_engine()
        engine.handle("/start")
        replies = engine.handle("یه چیزی نامربوط xyz")
        self.assertIn("متوجه نشدم", replies[0].text)
        self.assertEqual(engine.state, State.IDLE)


class FaqFlowTests(unittest.TestCase):
    def test_faq_list_and_selection_by_number(self):
        engine = make_engine()
        engine.handle("/start")
        replies = engine.handle(BTN_FAQ)
        self.assertEqual(engine.state, State.FAQ)
        self.assertIn("هزینهٔ ارسال", replies[0].text)
        replies = engine.handle("1")
        self.assertIn("هزینهٔ ارسال", replies[0].text)

    def test_free_text_faq_from_main_menu(self):
        engine = make_engine()
        engine.handle("/start")
        replies = engine.handle("هزینه ارسال چقدر است؟")
        self.assertIn("تومان", replies[0].text)
        self.assertNotIn("متوجه نشدم", replies[0].text)


class OrderFlowTests(unittest.TestCase):
    def test_full_purchase_saves_order(self):
        store = OrderStore(":memory:")
        engine = make_engine(store)
        go_to_product(engine)
        engine.handle(BTN_ORDER)
        self.assertEqual(engine.state, State.COLLECT_NAME)
        engine.handle("محمد هادی غلامی")
        self.assertEqual(engine.state, State.COLLECT_PHONE)
        engine.handle("۰۹۱۲۳۴۵۶۷۸۹")
        self.assertEqual(engine.state, State.COLLECT_ADDRESS)
        replies = engine.handle("تهران، خیابان ولیعصر، پلاک ۱۲۳، واحد ۴")
        self.assertEqual(engine.state, State.CONFIRM)
        self.assertIn("خلاصهٔ سفارش", replies[0].text)
        self.assertIn("09123456789", replies[0].text)  # normalized phone
        replies = engine.handle(BTN_CONFIRM)
        self.assertEqual(engine.state, State.DONE)
        self.assertIn("ثبت شد", replies[0].text)

        self.assertEqual(store.count(), 1)
        saved = store.list_orders()[0]
        self.assertEqual(saved.product_id, "earbuds-01")
        self.assertEqual(saved.price_toman, 1450000)
        self.assertEqual(saved.customer_name, "محمد هادی غلامی")
        self.assertEqual(saved.phone, "09123456789")
        self.assertEqual(saved.status, "ثبت‌شده")
        self.assertTrue(saved.created_at)
        store.close()

    def test_invalid_phone_keeps_user_in_phone_state(self):
        engine = make_engine(OrderStore(":memory:"))
        go_to_product(engine)
        engine.handle(BTN_ORDER)
        engine.handle("محمد هادی غلامی")
        replies = engine.handle("123")
        self.assertEqual(engine.state, State.COLLECT_PHONE)
        self.assertIn("معتبر نیست", replies[0].text)
        engine.handle("09123456789")  # retry succeeds
        self.assertEqual(engine.state, State.COLLECT_ADDRESS)

    def test_invalid_name_and_address_are_rejected(self):
        engine = make_engine(OrderStore(":memory:"))
        go_to_product(engine)
        engine.handle(BTN_ORDER)
        engine.handle("12")
        self.assertEqual(engine.state, State.COLLECT_NAME)
        engine.handle("محمد هادی غلامی")
        engine.handle("09123456789")
        engine.handle("تهران")
        self.assertEqual(engine.state, State.COLLECT_ADDRESS)

    def test_cancel_mid_order_saves_nothing(self):
        store = OrderStore(":memory:")
        engine = make_engine(store)
        go_to_product(engine)
        engine.handle(BTN_ORDER)
        engine.handle("محمد هادی غلامی")
        replies = engine.handle("لغو")
        self.assertIn("لغو شد", replies[0].text)
        self.assertEqual(engine.state, State.IDLE)
        self.assertEqual(store.count(), 0)
        store.close()

    def test_confirm_requires_explicit_confirmation(self):
        store = OrderStore(":memory:")
        engine = make_engine(store)
        go_to_product(engine)
        engine.handle(BTN_ORDER)
        engine.handle("محمد هادی غلامی")
        engine.handle("09123456789")
        engine.handle("تهران، خیابان ولیعصر، پلاک ۱۲۳")
        engine.handle("باشه")  # not the confirm button
        self.assertEqual(engine.state, State.CONFIRM)
        self.assertEqual(store.count(), 0)
        store.close()


class SessionManagerTests(unittest.TestCase):
    def test_sessions_are_isolated_per_chat(self):
        manager = SessionManager(load_catalog(default_catalog_path()),
                                 OrderStore(":memory:"))
        manager.handle("chat-a", "/start")
        manager.handle("chat-a", BTN_CATEGORIES)
        replies_b = manager.handle("chat-b", "/start")
        self.assertIn(BTN_CATEGORIES, replies_b[0].options)
        # chat-a is still in the categories state, chat-b in idle:
        replies_a = manager.handle("chat-a", "هدفون و هندزفری")
        self.assertIn("هندزفری", replies_a[0].text)
        replies_b = manager.handle("chat-b", "هدفون و هندزفری")
        self.assertIn("متوجه نشدم", replies_b[0].text)


if __name__ == "__main__":
    unittest.main()
