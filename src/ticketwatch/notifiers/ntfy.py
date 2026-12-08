from __future__ import annotations

import os

import httpx

from .base import Message, Notifier


class Ntfy(Notifier):
    """ntfy.sh push notifications (no account needed). Set NTFY_TOPIC, optionally NTFY_SERVER."""

    name = "ntfy"

    def __init__(self, topic_env: str = "NTFY_TOPIC", server: str = "https://ntfy.sh", **_: object):
        self.topic = os.environ.get(topic_env, "")
        self.server = os.environ.get("NTFY_SERVER", server).rstrip("/")
        if not self.topic:
            raise ValueError(f"ntfy needs the env var {topic_env}")

    def send(self, msg: Message) -> None:
        headers = {"Title": msg.title.encode("ascii", "ignore").decode() or "Tickets open", "Priority": "high"}
        if msg.url:
            headers["Click"] = msg.url
        try:
            r = httpx.post(f"{self.server}/{self.topic}", content=chr(10).join(msg.lines).encode(),
                           headers=headers, timeout=20)
        except httpx.HTTPError as e:                      # the topic is a secret: never echo the URL
            raise RuntimeError(f"ntfy request failed: {type(e).__name__}") from None
        if r.status_code >= 300:
            raise RuntimeError(f"ntfy rejected the message (HTTP {r.status_code})")
