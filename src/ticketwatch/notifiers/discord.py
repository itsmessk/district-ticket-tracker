from __future__ import annotations

import os

import httpx

from .base import Message, Notifier


class Discord(Notifier):
    """Discord channel webhook. Set DISCORD_WEBHOOK_URL."""

    name = "discord"

    def __init__(self, url_env: str = "DISCORD_WEBHOOK_URL", **_: object):
        self.url = os.environ.get(url_env, "")
        if not self.url:
            raise ValueError(f"Discord needs the env var {url_env}")

    def send(self, msg: Message) -> None:
        content = (f"**{msg.title}**" + chr(10) + chr(10).join(msg.lines) + chr(10) + msg.url)[:1900]
        try:
            r = httpx.post(self.url, json={"content": content}, timeout=20)
        except httpx.HTTPError as e:                      # never echo the webhook URL (it is a secret)
            raise RuntimeError(f"Discord request failed: {type(e).__name__}") from None
        if r.status_code >= 300:
            raise RuntimeError(f"Discord rejected the message (HTTP {r.status_code})")
