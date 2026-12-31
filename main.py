"""Entry point.

    python main.py --demo         offline scripted demo (no token needed)
    python main.py --interactive  chat with the engine in the terminal
    python main.py                run the real Telegram bot if
                                  TELEGRAM_BOT_TOKEN is set, otherwise
                                  run the offline demo (this is also the
                                  Docker default, so the container does
                                  something useful with no secrets)

The bot token is read only from the TELEGRAM_BOT_TOKEN environment
variable; without it no network request is attempted.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import demo  # noqa: E402
from app.catalog import default_catalog_path, load_catalog  # noqa: E402
from app.orders import OrderStore  # noqa: E402
from app.telegram_transport import MissingTokenError, TelegramBot  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Telegram sales-assistant automation")
    parser.add_argument("--demo", action="store_true",
                        help="run the offline scripted demo")
    parser.add_argument("--interactive", action="store_true",
                        help="chat with the conversation engine in the terminal")
    parser.add_argument("--db", default=os.environ.get("ORDERS_DB", "orders.db"),
                        help="SQLite file for orders (default: $ORDERS_DB or orders.db)")
    parser.add_argument("--catalog",
                        default=os.environ.get("CATALOG_PATH") or None,
                        help="catalog JSON path (default: $CATALOG_PATH or data/catalog.json)")
    args = parser.parse_args(argv)

    if args.demo or args.interactive:
        demo_args = ["--db", "demo_orders.db" if args.db == "orders.db" else args.db]
        if args.interactive:
            demo_args.append("--interactive")
        if args.catalog:
            demo_args += ["--catalog", args.catalog]
        return demo.main(demo_args)

    if not os.environ.get("TELEGRAM_BOT_TOKEN", "").strip():
        print("TELEGRAM_BOT_TOKEN is not set, so no Telegram connection "
              "will be attempted. Running the offline demo instead.\n"
              "To run the real bot, set TELEGRAM_BOT_TOKEN (see "
              ".env.example) and start again.\n")
        demo_args = ["--db", "demo_orders.db"]
        if args.catalog:
            demo_args += ["--catalog", args.catalog]
        return demo.main(demo_args)

    catalog = load_catalog(args.catalog or default_catalog_path())
    store = OrderStore(args.db)
    try:
        bot = TelegramBot.from_env(catalog, store)
    except MissingTokenError as exc:  # pragma: no cover - guarded above
        print(str(exc))
        return 2
    try:
        bot.run_polling()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
