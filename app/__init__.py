"""Telegram sales-assistant automation (portfolio project).

The package is split on purpose:

* ``app.catalog`` / ``app.engine`` / ``app.orders`` -- pure-Python core logic,
  fully testable without a Telegram token or any network access.
* ``app.telegram_transport`` -- a thin adapter that only talks to the
  Telegram Bot API and forwards text to/from the engine.
* ``app.demo`` -- a scripted / interactive terminal simulation.
"""

__all__ = ["catalog", "engine", "orders", "telegram_transport", "demo"]
