"""Pure-Python conversation engine (the core logic).

This is a small explicit state machine::

    idle ──► categories ──► products ──► product detail ──► order form
      ▲           │              │              │           (name → phone
      │           └──► faq ◄─────┴──────────────┘            → address)
      └──────────────────── confirmation ◄───────────────────┘

It knows nothing about Telegram: input is a plain string, output is a
list of :class:`Reply` objects (text + suggested button labels). The
Telegram adapter, the terminal demo and the unit tests all drive the
exact same engine, which is what makes the logic testable without a
token or a network.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum

from .catalog import Catalog, Product, format_price, normalize_digits, normalize_text
from .orders import Order, OrderStore

# Button labels (also accepted as typed text, so the demo/tests can
# "press" a button by sending its label).
BTN_CATEGORIES = "مشاهدهٔ دسته‌بندی‌ها"
BTN_FAQ = "پرسش‌های متداول"
BTN_SHOP_INFO = "اطلاعات فروشگاه"
BTN_ORDER = "ثبت سفارش"
BTN_BACK = "بازگشت"
BTN_MAIN_MENU = "منوی اصلی"
BTN_CONFIRM = "تأیید سفارش"
BTN_CANCEL = "لغو سفارش"

MAIN_MENU = [BTN_CATEGORIES, BTN_FAQ, BTN_SHOP_INFO]


class State(Enum):
    IDLE = "idle"
    CATEGORIES = "categories"
    PRODUCTS = "products"
    PRODUCT_DETAIL = "product_detail"
    FAQ = "faq"
    COLLECT_NAME = "collect_name"
    COLLECT_PHONE = "collect_phone"
    COLLECT_ADDRESS = "collect_address"
    CONFIRM = "confirm"
    DONE = "done"


@dataclass(frozen=True)
class Reply:
    """One bot message: text plus optional suggested replies (buttons)."""

    text: str
    options: tuple[str, ...] = ()


# ---------------------------------------------------------------------------
# Order-form validation (pure functions, unit tested directly)
# ---------------------------------------------------------------------------


def validate_name(text: str) -> str | None:
    """Return the cleaned name, or ``None`` if it does not look like one."""
    name = " ".join(text.strip().split())
    if len(name) < 3 or name.replace(" ", "").isdigit():
        return None
    return name


def validate_phone(text: str) -> str | None:
    """Validate/normalize an Iranian mobile number.

    Accepts Persian/Arabic digits, spaces/dashes, and the ``+98`` /
    ``0098`` / ``98`` prefixes. Returns the canonical ``09xxxxxxxxx``
    form, or ``None`` when invalid.
    """
    digits = re.sub(r"[\s\-()]", "", normalize_digits(text.strip()))
    if digits.startswith("+98"):
        digits = "0" + digits[3:]
    elif digits.startswith("0098"):
        digits = "0" + digits[4:]
    elif digits.startswith("98") and len(digits) == 12:
        digits = "0" + digits[2:]
    if re.fullmatch(r"09\d{9}", digits):
        return digits
    return None


def validate_address(text: str) -> str | None:
    """Return the cleaned address, or ``None`` if it is too short."""
    address = " ".join(text.strip().split())
    if len(address) < 10:
        return None
    return address


# ---------------------------------------------------------------------------
# Conversation engine (one instance == one customer's conversation)
# ---------------------------------------------------------------------------


@dataclass
class ConversationEngine:
    catalog: Catalog
    order_store: OrderStore | None = None
    chat_id: str | None = None

    state: State = field(default=State.IDLE, init=False)
    _category_id: str | None = field(default=None, init=False)
    _product: Product | None = field(default=None, init=False)
    _customer_name: str = field(default="", init=False)
    _phone: str = field(default="", init=False)
    _address: str = field(default="", init=False)
    last_order: Order | None = field(default=None, init=False)

    # -- public API ------------------------------------------------------
    def handle(self, text: str) -> list[Reply]:
        """Process one user message and return the bot's replies."""
        raw = (text or "").strip()
        normalized = normalize_text(raw)

        # Global commands work from (almost) every state.
        if normalized in {"start", "شروع", "سلام", "منوی اصلی"} or raw == "/start":
            return self._show_main_menu(welcome=True)
        if normalized in {"لغو", "لغو سفارش", "cancel"} or raw == "/cancel":
            return self._cancel()

        handler = {
            State.IDLE: self._handle_idle,
            State.CATEGORIES: self._handle_categories,
            State.PRODUCTS: self._handle_products,
            State.PRODUCT_DETAIL: self._handle_product_detail,
            State.FAQ: self._handle_faq,
            State.COLLECT_NAME: self._handle_name,
            State.COLLECT_PHONE: self._handle_phone,
            State.COLLECT_ADDRESS: self._handle_address,
            State.CONFIRM: self._handle_confirm,
            State.DONE: self._handle_idle,
        }[self.state]
        return handler(raw, normalized)

    # -- helpers ---------------------------------------------------------
    def _reset_order_form(self) -> None:
        self._customer_name = self._phone = self._address = ""

    def _show_main_menu(self, welcome: bool = False) -> list[Reply]:
        self.state = State.IDLE
        self._reset_order_form()
        shop = self.catalog.shop
        intro = (
            f"سلام! به {shop.name} خوش آمدید. 🌿\n{shop.description}\n\n"
            if welcome else ""
        )
        return [Reply(
            intro + "چه کاری می‌توانم برایتان انجام دهم؟\n"
                    "یکی از گزینه‌ها را انتخاب کنید، یا سؤالتان را بنویسید "
                    "(مثلاً: «هزینهٔ ارسال چقدر است؟»).",
            tuple(MAIN_MENU),
        )]

    def _cancel(self) -> list[Reply]:
        was_ordering = self.state in {
            State.COLLECT_NAME, State.COLLECT_PHONE,
            State.COLLECT_ADDRESS, State.CONFIRM,
        }
        self._reset_order_form()
        menu = self._show_main_menu()
        note = "سفارش لغو شد. " if was_ordering else ""
        return [Reply(note + menu[0].text, menu[0].options)]

    def _unknown(self, hint: str) -> list[Reply]:
        return [Reply(f"متوجه نشدم. {hint}")]

    @staticmethod
    def _pick_index(normalized: str, count: int) -> int | None:
        """Interpret a typed number (1-based) as a list index."""
        if normalized.isdigit():
            index = int(normalized) - 1
            if 0 <= index < count:
                return index
        return None

    # -- states ----------------------------------------------------------
    def _handle_idle(self, raw: str, normalized: str) -> list[Reply]:
        if normalized == normalize_text(BTN_CATEGORIES):
            return self._show_categories()
        if normalized == normalize_text(BTN_FAQ):
            return self._show_faq_list()
        if normalized == normalize_text(BTN_SHOP_INFO):
            return self._show_shop_info()
        faq = self.catalog.match_faq(raw)
        if faq is not None:
            return [Reply(faq.answer, tuple(MAIN_MENU))]
        return self._unknown(
            "لطفاً یکی از گزینه‌های منو را انتخاب کنید یا /start را بفرستید.")

    def _show_shop_info(self) -> list[Reply]:
        shop = self.catalog.shop
        lines = [f"🏪 {shop.name}"]
        if shop.description:
            lines.append(shop.description)
        if shop.working_hours:
            lines.append(f"ساعات کاری: {shop.working_hours}")
        if shop.phone:
            lines.append(f"تلفن: {shop.phone}")
        if shop.address:
            lines.append(f"آدرس: {shop.address}")
        return [Reply("\n".join(lines), tuple(MAIN_MENU))]

    def _show_categories(self) -> list[Reply]:
        self.state = State.CATEGORIES
        lines = ["دسته‌بندی‌ها:"]
        options = []
        for i, category in enumerate(self.catalog.categories, start=1):
            lines.append(f"{i}. {category.name}")
            options.append(category.name)
        lines.append("\nنام یا شمارهٔ دسته را بفرستید.")
        return [Reply("\n".join(lines), tuple(options + [BTN_MAIN_MENU]))]

    def _handle_categories(self, raw: str, normalized: str) -> list[Reply]:
        categories = self.catalog.categories
        index = self._pick_index(normalized, len(categories))
        chosen = categories[index] if index is not None else next(
            (c for c in categories if normalize_text(c.name) == normalized), None)
        if chosen is None:
            faq = self.catalog.match_faq(raw)
            if faq is not None:
                return [Reply(faq.answer)]
            return self._unknown("نام یا شمارهٔ یکی از دسته‌بندی‌ها را بفرستید.")
        return self._show_products(chosen.id)

    def _show_products(self, category_id: str) -> list[Reply]:
        self.state = State.PRODUCTS
        self._category_id = category_id
        category = self.catalog.category_by_id(category_id)
        products = self.catalog.products_in_category(category_id)
        lines = [f"محصولات «{category.name if category else ''}»:"]
        options = []
        for i, product in enumerate(products, start=1):
            stock = "" if product.in_stock else " (ناموجود)"
            lines.append(f"{i}. {product.name} — {format_price(product.price_toman)}{stock}")
            options.append(product.name)
        lines.append("\nنام یا شمارهٔ محصول را بفرستید تا جزئیاتش را ببینید.")
        return [Reply("\n".join(lines), tuple(options + [BTN_BACK, BTN_MAIN_MENU]))]

    def _handle_products(self, raw: str, normalized: str) -> list[Reply]:
        if normalized == normalize_text(BTN_BACK):
            return self._show_categories()
        products = self.catalog.products_in_category(self._category_id or "")
        index = self._pick_index(normalized, len(products))
        chosen = products[index] if index is not None else next(
            (p for p in products if normalize_text(p.name) == normalized), None)
        if chosen is None:
            return self._unknown("نام یا شمارهٔ یکی از محصولات این دسته را بفرستید.")
        return self._show_product_detail(chosen)

    def _show_product_detail(self, product: Product) -> list[Reply]:
        self.state = State.PRODUCT_DETAIL
        self._product = product
        stock_line = "✅ موجود است." if product.in_stock else "❌ فعلاً ناموجود است."
        text = (
            f"{product.name}\n"
            f"قیمت: {format_price(product.price_toman)}\n"
            f"{product.description}\n{stock_line}"
        )
        options = ([BTN_ORDER] if product.in_stock else []) + [BTN_BACK, BTN_MAIN_MENU]
        return [Reply(text, tuple(options))]

    def _handle_product_detail(self, raw: str, normalized: str) -> list[Reply]:
        if normalized == normalize_text(BTN_BACK):
            return self._show_products(self._category_id or "")
        if normalized == normalize_text(BTN_ORDER):
            if self._product is None:
                return self._show_categories()
            if not self._product.in_stock:
                return [Reply("این محصول فعلاً ناموجود است و قابل سفارش نیست.",
                              (BTN_BACK, BTN_MAIN_MENU))]
            self._reset_order_form()
            self.state = State.COLLECT_NAME
            return [Reply(
                f"سفارش «{self._product.name}» "
                f"({format_price(self._product.price_toman)}).\n"
                "نام و نام خانوادگی‌تان را بنویسید. "
                "هر وقت خواستید با «لغو» می‌توانید انصراف دهید.")]
        faq = self.catalog.match_faq(raw)
        if faq is not None:
            return [Reply(faq.answer)]
        return self._unknown(
            f"برای خرید «{BTN_ORDER}» و برای برگشت «{BTN_BACK}» را انتخاب کنید.")

    def _show_faq_list(self) -> list[Reply]:
        self.state = State.FAQ
        lines = ["پرسش‌های متداول:"]
        options = []
        for i, faq in enumerate(self.catalog.faqs, start=1):
            lines.append(f"{i}. {faq.question}")
            options.append(faq.question)
        lines.append("\nشمارهٔ سؤال را بفرستید، یا سؤالتان را با کلمات خودتان بنویسید.")
        return [Reply("\n".join(lines), tuple(options + [BTN_MAIN_MENU]))]

    def _handle_faq(self, raw: str, normalized: str) -> list[Reply]:
        faqs = self.catalog.faqs
        index = self._pick_index(normalized, len(faqs))
        chosen = faqs[index] if index is not None else next(
            (f for f in faqs if normalize_text(f.question) == normalized), None)
        if chosen is None:
            chosen = self.catalog.match_faq(raw)
        if chosen is None:
            return self._unknown("شمارهٔ یکی از سؤال‌ها را بفرستید یا سؤالتان را واضح‌تر بنویسید.")
        return [Reply(chosen.answer, (BTN_FAQ, BTN_MAIN_MENU))]

    # -- order form ------------------------------------------------------
    def _handle_name(self, raw: str, normalized: str) -> list[Reply]:
        name = validate_name(raw)
        if name is None:
            return [Reply("نام معتبر نیست؛ لطفاً نام و نام خانوادگی‌تان را کامل بنویسید.")]
        self._customer_name = name
        self.state = State.COLLECT_PHONE
        return [Reply("ممنون. شمارهٔ موبایل‌تان را بنویسید (مثلاً 09123456789).")]

    def _handle_phone(self, raw: str, normalized: str) -> list[Reply]:
        phone = validate_phone(raw)
        if phone is None:
            return [Reply(
                "شمارهٔ موبایل معتبر نیست؛ باید ۱۱ رقم و با ۰۹ شروع شود "
                "(مثلاً 09123456789). دوباره بنویسید.")]
        self._phone = phone
        self.state = State.COLLECT_ADDRESS
        return [Reply("آدرس کامل پستی‌تان را بنویسید (شهر، خیابان، پلاک، کد پستی اگر دارید).")]

    def _handle_address(self, raw: str, normalized: str) -> list[Reply]:
        address = validate_address(raw)
        if address is None:
            return [Reply("آدرس خیلی کوتاه است؛ لطفاً آدرس کامل‌تری بنویسید.")]
        self._address = address
        self.state = State.CONFIRM
        assert self._product is not None  # set before entering the form
        summary = (
            "خلاصهٔ سفارش:\n"
            f"• کالا: {self._product.name}\n"
            f"• قیمت: {format_price(self._product.price_toman)}\n"
            f"• نام: {self._customer_name}\n"
            f"• موبایل: {self._phone}\n"
            f"• آدرس: {self._address}\n\n"
            "اگر درست است «تأیید سفارش» را انتخاب کنید."
        )
        return [Reply(summary, (BTN_CONFIRM, BTN_CANCEL))]

    def _handle_confirm(self, raw: str, normalized: str) -> list[Reply]:
        if normalized != normalize_text(BTN_CONFIRM):
            return self._unknown(
                f"برای ثبت نهایی «{BTN_CONFIRM}» و برای انصراف «{BTN_CANCEL}» را انتخاب کنید.")
        assert self._product is not None
        order = Order(
            product_id=self._product.id,
            product_name=self._product.name,
            price_toman=self._product.price_toman,
            customer_name=self._customer_name,
            phone=self._phone,
            address=self._address,
            chat_id=self.chat_id,
        )
        if self.order_store is not None:
            order = self.order_store.save(order)
        self.last_order = order
        self.state = State.DONE
        order_ref = f"شمارهٔ سفارش شما: {order.id}\n" if order.id is not None else ""
        return [Reply(
            "سفارش‌تان ثبت شد. ممنون از خریدتان! 🎉\n"
            f"{order_ref}"
            "فروشگاه برای هماهنگی پرداخت و ارسال با شما تماس می‌گیرد.",
            tuple(MAIN_MENU),
        )]


class SessionManager:
    """One :class:`ConversationEngine` per chat id (in-memory sessions).

    Sessions are intentionally in-memory: restarting the bot resets
    half-finished conversations. That is an honest, documented
    limitation of this portfolio version (see README).
    """

    def __init__(self, catalog: Catalog,
                 order_store: OrderStore | None = None) -> None:
        self.catalog = catalog
        self.order_store = order_store
        self._sessions: dict[str, ConversationEngine] = {}

    def handle(self, chat_id: str | int, text: str) -> list[Reply]:
        key = str(chat_id)
        engine = self._sessions.get(key)
        if engine is None:
            engine = ConversationEngine(
                catalog=self.catalog, order_store=self.order_store,
                chat_id=key)
            self._sessions[key] = engine
        return engine.handle(text)
