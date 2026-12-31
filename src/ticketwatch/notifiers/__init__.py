from __future__ import annotations

from .base import Message, Notifier
from .console import Console
from .discord import Discord
from .email import Email
from .ntfy import Ntfy
from .telegram import Telegram

NOTIFIERS: dict[str, type[Notifier]] = {
    "console": Console, "telegram": Telegram, "ntfy": Ntfy, "discord": Discord, "email": Email,
}


def build_notifier(spec: dict) -> Notifier:
    spec = dict(spec)
    kind = str(spec.pop("type", "")).lower()
    if kind not in NOTIFIERS:
        raise ValueError(f"Unknown notifier '{kind}'. Available: {', '.join(NOTIFIERS)}")
    return NOTIFIERS[kind](**spec)


__all__ = ["Message", "Notifier", "build_notifier", "NOTIFIERS"]
