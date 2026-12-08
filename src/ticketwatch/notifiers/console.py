from __future__ import annotations

from .base import Message, Notifier


class Console(Notifier):
    name = "console"

    def __init__(self, **_: object) -> None:
        pass

    def send(self, msg: Message) -> None:
        print("\n" + "=" * 60 + "\n" + msg.text() + "\n" + "=" * 60, flush=True)
