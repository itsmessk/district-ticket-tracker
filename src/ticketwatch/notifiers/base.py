from __future__ import annotations

import html
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class Message:
    title: str
    lines: list[str]            # plain lines of body text
    url: str = ""
    rich: str = ""            # optional HTML body (Telegram); plain notifiers use `lines`

    def text(self) -> str:
        out = [self.title, "", *self.lines]
        if self.url:
            out += ["", self.url]
        return "\n".join(out)

    def html(self) -> str:
        body = [self.rich] if self.rich else [html.escape(x) for x in self.lines]
        out = [f"<b>{html.escape(self.title)}</b>", "", *body]
        if self.url:
            out += ["", f'<a href="{html.escape(self.url, quote=True)}">Book now</a>']
        return "\n".join(out)


class Notifier(ABC):
    name: str

    @abstractmethod
    def send(self, msg: Message) -> None:
        """Deliver the message. Raise on failure so the runner does not mark it as sent."""
