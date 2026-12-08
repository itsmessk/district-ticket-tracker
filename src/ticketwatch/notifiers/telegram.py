from __future__ import annotations

import os

import httpx

from .base import Message, Notifier


class Telegram(Notifier):
    """Telegram bot. Token and chat id come from env vars, never from the config file."""

    name = "telegram"

    def __init__(self, token_env: str = "TELEGRAM_BOT_TOKEN", chat_id_env: str = "TELEGRAM_CHAT_ID", **_: object):
        self.token = os.environ.get(token_env, "")
        self.chat_id = os.environ.get(chat_id_env, "")
        if not self.token or not self.chat_id:
            raise ValueError(f"Telegram needs the env vars {token_env} and {chat_id_env} (see .env.example)")

    def send(self, msg: Message) -> None:
        try:
            r = httpx.post(
                f"https://api.telegram.org/bot{self.token}/sendMessage",
                json={"chat_id": self.chat_id, "text": msg.html(), "parse_mode": "HTML",
                      "disable_web_page_preview": True},
                timeout=20,
            )
        except httpx.HTTPError as e:                      # never echo the URL: it contains the bot token
            raise RuntimeError(f"Telegram request failed: {type(e).__name__}") from None
        if r.status_code != 200:
            # do not echo the URL: it contains the bot token
            raise RuntimeError(f"Telegram rejected the message (HTTP {r.status_code}): {r.text[:200]}")
