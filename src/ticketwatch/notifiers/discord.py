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
        r = httpx.post(self.url, json={"content": f"**{msg.title}**\n" + "\n".join(msg.lines) + f"\n{msg.url}"[:1900]},
                       timeout=20)
        r.raise_for_status()
