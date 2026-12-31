from __future__ import annotations

import os

import httpx

from .base import Message, Notifier


class Email(Notifier):
    """Email through Resend (https://resend.com, free tier). Env: RESEND_API_KEY, EMAIL_TO, EMAIL_FROM.

    EMAIL_FROM defaults to Resend's test sender, which can only deliver to your own Resend account email.
    """

    name = "email"

    def __init__(self, **_: object):
        self.key = os.environ.get("RESEND_API_KEY", "")
        self.to = [x.strip() for x in os.environ.get("EMAIL_TO", "").split(",") if x.strip()]
        self.sender = os.environ.get("EMAIL_FROM", "ticketwatch <onboarding@resend.dev>")
        if not self.key or not self.to:
            raise ValueError("Email needs the env vars RESEND_API_KEY and EMAIL_TO (see .env.example)")

    def send(self, msg: Message) -> None:
        try:
            r = httpx.post("https://api.resend.com/emails", timeout=20,
                           headers={"Authorization": f"Bearer {self.key}"},
                           json={"from": self.sender, "to": self.to, "subject": msg.title[:150],
                                 "html": "<pre style=\"font-family:monospace\">" + msg.html().replace("\n", "<br>") + "</pre>",
                                 "text": msg.text()})
        except httpx.HTTPError as e:                      # never echo request details (the key is a secret)
            raise RuntimeError(f"Email request failed: {type(e).__name__}") from None
        if r.status_code >= 300:
            raise RuntimeError(f"Resend rejected the email (HTTP {r.status_code}): {r.text[:200]}")
