"""Offline demo: a full purchase conversation in the terminal.

No Telegram token and no network are involved -- the demo drives the
same conversation engine the real bot uses, with the bundled sample
catalog, and saves the resulting demo order to a local SQLite file.

Usage:
    python -m app.demo              # scripted walkthrough
    python -m app.demo --interactive
    python -m app.demo --db /tmp/demo_orders.db
"""

from __future__ import annotations

import argparse
from pathlib import Path

from .catalog import default_catalog_path, load_catalog
from .engine import ConversationEngine
from .orders import OrderStore

# A complete scripted purchase: browse -> product -> FAQ detour is not
# included so the flow stays linear; FAQ is covered by the tests.
SCRIPTED_INPUTS = [
    "/start",
    "مشاهدهٔ دسته‌بندی‌ها",
    "هدفون و هندزفری",
    "هندزفری بی‌سیم بلوتوثی",
    "ثبت سفارش",
    "محمد هادی غلامی",
    "۰۹۱۲۳۴۵۶۷۸۹",  # Persian digits on purpose: validation normalizes them
    "تهران، خیابان ولیعصر، پلاک ۱۲۳، واحد ۴",
    "تأیید سفارش",
]


def run_scripted(db_path: str | Path = "demo_orders.db",
                 catalog_path: str | Path | None = None) -> int:
    """Run the scripted conversation; returns the saved order id."""
    catalog = load_catalog(catalog_path or default_catalog_path())
    with OrderStore(db_path) as store:
        engine = ConversationEngine(catalog, order_store=store, chat_id="demo")
        print("=== دموی آفلاین ربات فروش (بدون تلگرام و بدون شبکه) ===\n")
        for user_text in SCRIPTED_INPUTS:
            print(f"👤 کاربر: {user_text}")
            for reply in engine.handle(user_text):
                print(f"🤖 ربات: {reply.text}")
                if reply.options:
                    print("   گزینه‌ها: " + " | ".join(reply.options))
            print()
        order = engine.last_order
        assert order is not None and order.id is not None, "demo order not saved"
        saved = store.get(order.id)
        assert saved is not None
        print(f"✅ سفارش دمو در دیتابیس ذخیره شد: id={saved.id} "
              f"کالا={saved.product_name} قیمت={saved.price_toman} تومان "
              f"مشتری={saved.customer_name} موبایل={saved.phone} "
              f"وضعیت={saved.status} زمان={saved.created_at}")
        print(f"   فایل دیتابیس: {db_path}")
        return saved.id


def run_interactive(db_path: str | Path = "demo_orders.db",
                    catalog_path: str | Path | None = None) -> None:
    """Let a human chat with the engine in the terminal."""
    catalog = load_catalog(catalog_path or default_catalog_path())
    with OrderStore(db_path) as store:
        engine = ConversationEngine(catalog, order_store=store, chat_id="demo")
        print("حالت تعاملی — پیام بنویسید؛ برای خروج: exit")
        for reply in engine.handle("/start"):
            print(f"🤖 {reply.text}")
            if reply.options:
                print("   گزینه‌ها: " + " | ".join(reply.options))
        while True:
            try:
                user_text = input("👤 شما: ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if user_text.lower() in {"exit", "quit", "خروج"}:
                break
            if not user_text:
                continue
            for reply in engine.handle(user_text):
                print(f"🤖 {reply.text}")
                if reply.options:
                    print("   گزینه‌ها: " + " | ".join(reply.options))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Offline demo of the Telegram sales assistant")
    parser.add_argument("--interactive", action="store_true",
                        help="chat with the engine yourself instead of the script")
    parser.add_argument("--db", default="demo_orders.db",
                        help="SQLite file for demo orders (default: demo_orders.db)")
    parser.add_argument("--catalog", default=None,
                        help="path to a catalog JSON file (default: data/catalog.json)")
    args = parser.parse_args(argv)
    if args.interactive:
        run_interactive(args.db, args.catalog)
    else:
        run_scripted(args.db, args.catalog)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
