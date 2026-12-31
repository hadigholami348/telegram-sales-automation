"""Thin Telegram transport layer (stdlib ``urllib`` only).

Responsibilities are intentionally narrow: poll the Bot API for updates,
hand each text message to the :class:`~app.engine.SessionManager`, and
send the engine's replies back (with a reply keyboard built from the
reply options). All conversation logic lives in ``app.engine``.

The token comes only from the ``TELEGRAM_BOT_TOKEN`` environment
variable. Without it, constructing/running the bot raises immediately
and **no network request is ever attempted** -- which is also why the
tests and the demo never touch the network.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Callable

from .catalog import Catalog
from .engine import Reply, SessionManager
from .orders import OrderStore

API_BASE = "https://api.telegram.org"

# A transport callable: (url, payload dict) -> parsed JSON response dict.
# Injecting a fake one in tests keeps them fully offline.
HttpPost = Callable[[str, dict], dict]


class MissingTokenError(RuntimeError):
    """Raised when no Telegram bot token is configured."""


def token_from_env(env: dict | None = None) -> str:
    """Return the bot token from the environment, or raise."""
    token = (env if env is not None else os.environ).get(
        "TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise MissingTokenError(
            "TELEGRAM_BOT_TOKEN is not set; refusing to contact Telegram. "
            "Set it in your environment (see .env.example) or run the "
            "offline demo: python main.py --demo")
    return token


def build_send_payload(chat_id: str | int, reply: Reply) -> dict:
    """Build a Bot API ``sendMessage`` payload for one engine reply."""
    payload: dict = {"chat_id": chat_id, "text": reply.text}
    if reply.options:
        payload["reply_markup"] = {
            "keyboard": [[{"text": option}] for option in reply.options],
            "resize_keyboard": True,
            "one_time_keyboard": False,
        }
    return payload


def parse_update(update: dict) -> tuple[str, str] | None:
    """Extract ``(chat_id, text)`` from a Bot API update, or ``None``.

    Non-text updates (photos, stickers, edits, ...) are ignored.
    """
    message = update.get("message") or {}
    text = message.get("text")
    chat = message.get("chat") or {}
    if not isinstance(text, str) or "id" not in chat:
        return None
    return str(chat["id"]), text


def _urllib_post(url: str, payload: dict, timeout: float = 35.0) -> dict:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


class TelegramBot:
    """Long-polling Bot API client wired to the conversation engine."""

    def __init__(self, token: str, catalog: Catalog,
                 order_store: OrderStore | None = None,
                 http_post: HttpPost | None = None) -> None:
        if not token or not token.strip():
            raise MissingTokenError(
                "empty Telegram token; refusing to contact Telegram")
        self._token = token.strip()
        self.sessions = SessionManager(catalog, order_store)
        self._http_post = http_post or _urllib_post
        self._offset: int | None = None

    @classmethod
    def from_env(cls, catalog: Catalog,
                 order_store: OrderStore | None = None) -> "TelegramBot":
        return cls(token_from_env(), catalog, order_store)

    def _api(self, method: str, payload: dict) -> dict:
        # The token is part of the URL path per the Bot API; it is never
        # logged or printed anywhere in this project.
        return self._http_post(f"{API_BASE}/bot{self._token}/{method}", payload)

    def handle_update(self, update: dict) -> list[dict]:
        """Process one update; returns the sendMessage payloads sent."""
        parsed = parse_update(update)
        if parsed is None:
            return []
        chat_id, text = parsed
        sent = []
        for reply in self.sessions.handle(chat_id, text):
            payload = build_send_payload(chat_id, reply)
            self._api("sendMessage", payload)
            sent.append(payload)
        return sent

    def poll_once(self, timeout: int = 30) -> int:
        """Fetch and handle one batch of updates; returns their count."""
        payload: dict = {"timeout": timeout}
        if self._offset is not None:
            payload["offset"] = self._offset
        response = self._api("getUpdates", payload)
        updates = response.get("result") or []
        for update in updates:
            self._offset = int(update["update_id"]) + 1
            self.handle_update(update)
        return len(updates)

    def run_polling(self) -> None:  # pragma: no cover - live loop
        """Run forever (long polling). Ctrl-C stops it."""
        print("Bot is polling for updates... (Ctrl-C to stop)")
        while True:
            try:
                self.poll_once()
            except urllib.error.URLError as exc:
                # Keep the loop alive on transient network errors, but
                # say what happened instead of failing silently.
                print(f"network error while polling: {exc}; retrying")
