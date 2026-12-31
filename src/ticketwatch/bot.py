from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import replace
from typing import Callable

import httpx

from .matching import _contains_words
from .models import Watch, norm
from .runtime import RuntimeStore

log = logging.getLogger("ticketwatch.bot")

HELP = """ticketwatch commands

/list - show what I'm watching
/shows [n] - everything on sale now for watch n (your filters applied)
/theatres [n] - theatres currently showing watch n (default 1)
/theatre add <n> <name> - only these theatres (repeat to add more)
/theatre remove <n> <name>
/theatre clear <n> - back to ALL theatres
/set <n> languages Tamil, Telugu
/set <n> formats IMAX, 3D
/set <n> dates 2026-12-19, 2026-12-20
/set <n> seats 2
/set <n> times 18:00-23:30 - only shows starting in that window (24h)
/set <n> seatalert 5 - alert when seats are released: a show (or one price
   tier, e.g. held-back top rows) gains this many seats. "off" disables it.
(use "clear" as the value to remove a filter)
/add <movie> @ <city> - watch another movie
/remove <n> - stop watching
/pause, /resume
/check - check right now
/interval <seconds> - how often to check (min 30)"""

COMMANDS = [("list", "What I'm watching"), ("shows", "Shows on sale now"), ("theatres", "Theatres showing the movie"),
            ("theatre", "Add/remove theatre filter"), ("set", "Language, format, dates, seats"),
            ("add", "Watch another movie"), ("remove", "Stop watching one"), ("pause", "Pause alerts"),
            ("resume", "Resume alerts"), ("check", "Check now"), ("interval", "Set check interval"),
            ("help", "All commands")]


def describe(i: int, w: Watch) -> str:
    def f(v):
        return ", ".join(v) if v else "any"
    return (f"{i}. {w.movie} ({w.city}) [{', '.join(w.providers)}]\n"
            f"   theatres: {f(w.theatres)}\n   languages: {f(w.languages)} | formats: {f(w.formats)}\n"
            f"   dates: {f(w.dates)} | times: {w.times or 'any'} | min seats: {w.min_seats}\n"
            f"   seat-release alert: {'+' + str(w.seat_alert) + ' seats' if w.seat_alert else 'off'}")


def _split(s: str) -> list[str]:
    return [x.strip() for x in s.split(",") if x.strip()]


class Commands:
    """Pure command handling, no network except the injected theatre lookup (easy to test)."""

    def __init__(self, store: RuntimeStore, wake: Callable[[], None],
                 lookup: Callable[[Watch], list[str]], default_interval: int,
                 shows_lookup: Callable[[Watch], list[str]] | None = None):
        self.store, self.wake, self.lookup, self.default_interval = store, wake, lookup, default_interval
        self.shows_lookup = shows_lookup

    def _watch(self, token: str | None) -> tuple[int, Watch] | str:
        try:
            n = 1 if token is None else int(token)
        except ValueError:
            return f"'{token}' is not a watch number. Send /list to see them."
        if not 1 <= n <= len(self.store.watches):
            return f"No watch number {n}. Send /list to see them."
        return n, self.store.watches[n - 1]

    def handle(self, text: str) -> str:
        text = text.strip()
        if not text.startswith("/"):
            return "Send /help to see what I can do."
        cmd, _, rest = text.partition(" ")
        cmd = cmd[1:].split("@")[0].lower()      # "/list@MyBot" -> "list"
        rest = rest.strip()
        fn = getattr(self, f"cmd_{cmd}", None)
        if not fn:
            return "Unknown command. Send /help."
        with self.store.lock:
            return fn(rest)

    # -- read-only -------------------------------------------------------------------
    def cmd_start(self, rest): return "Hi! I'll message you when tickets open.\n\n" + HELP
    def cmd_help(self, rest): return HELP

    def cmd_list(self, rest):
        s = self.store
        head = ("PAUSED" if s.paused else "Running") + f", checking every {s.interval or self.default_interval}s"
        if not s.watches:
            return head + "\nNothing is being watched. Use /add <movie> @ <city>"
        return head + "\n\n" + "\n\n".join(describe(i, w) for i, w in enumerate(s.watches, 1))

    def cmd_shows(self, rest):
        r = self._watch(rest or None)
        if isinstance(r, str):
            return r
        n, w = r
        if not self.shows_lookup:
            return "Not available."
        chunks = self.shows_lookup(w)
        if not chunks:
            return f"Nothing matching your filters is on sale for '{w.movie}' right now."
        gap = chr(10) * 2
        extra = f"{gap}...and {len(chunks) - 3} more. Narrow it with /theatre or /set." if len(chunks) > 3 else ""
        return gap.join(chunks[:3]) + extra

    def cmd_theatres(self, rest):
        r = self._watch(rest or None)
        if isinstance(r, str):
            return r
        n, w = r
        names = self.lookup(w)
        if not names:
            return f"No theatres are listing '{w.movie}' in {w.city} right now."
        return f"{len(names)} theatres showing {w.movie} in {w.city}:\n" + "\n".join(f"- {x}" for x in names)

    # -- changes ---------------------------------------------------------------------
    def _changed(self, msg: str) -> str:
        self.store.save()
        self.wake()
        return msg

    def cmd_theatre(self, rest):
        parts = rest.split(None, 2)
        if len(parts) < 2 or parts[0].lower() not in ("add", "remove", "clear"):
            return "Usage: /theatre add <n> <name> | /theatre remove <n> <name> | /theatre clear <n>"
        action = parts[0].lower()
        r = self._watch(parts[1])
        if isinstance(r, str):
            return r
        n, w = r
        name = parts[2].strip() if len(parts) > 2 else ""
        if action == "clear":
            w.theatres = []
            return self._changed(f"Watch {n}: now ALL theatres in {w.city}.")
        if not name:
            return f"Give a theatre name, e.g. /theatre {action} {n} PVR"
        if action == "add":
            if any(norm(name) == norm(t) for t in w.theatres):
                return f"'{name}' is already in the list."
            w.theatres.append(name)
            matches = [t for t in self.lookup(replace(w, theatres=[])) if _contains_words(t, name)]
            note = (f"Currently matches {len(matches)}: " + "; ".join(matches[:5])) if matches else \
                   "No theatre with that name is listing the movie yet. Saved anyway; I'll alert if one appears."
            return self._changed(f"Watch {n}: added '{name}'. Only your listed theatres will alert.\n{note}")
        before = len(w.theatres)
        w.theatres = [t for t in w.theatres if norm(t) != norm(name)]
        if len(w.theatres) == before:
            return f"'{name}' isn't in the list. Current: {', '.join(w.theatres) or 'ALL theatres'}"
        return self._changed(f"Watch {n}: removed '{name}'. Now: {', '.join(w.theatres) or 'ALL theatres'}")

    def cmd_set(self, rest):
        parts = rest.split(None, 2)
        if len(parts) < 3:
            return "Usage: /set <n> languages|formats|dates|times|seats|seatalert <value or clear>"
        r = self._watch(parts[0])
        if isinstance(r, str):
            return r
        n, w = r
        field, value = parts[1].lower(), parts[2].strip()
        clear = value.lower() == "clear"
        if field in ("languages", "formats"):
            setattr(w, field, [] if clear else _split(value))
        elif field == "dates":
            vals = [] if clear else _split(value)
            bad = [v for v in vals if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v)]
            if bad:
                return f"Dates must look like 2026-12-19. Bad: {', '.join(bad)}"
            w.dates = vals
        elif field in ("times", "time"):
            from .matching import parse_window
            if not clear and parse_window(value) is None:
                return "Times must look like 18:00-23:30 (24h clock), or 'clear'."
            w.times = "" if clear else value.replace(" ", "")
        elif field in ("seats", "min_seats"):
            if clear:
                w.min_seats = 1
            elif value.isdigit() and int(value) >= 1:
                w.min_seats = int(value)
            else:
                return "Seats must be a number, 1 or more."
        elif field in ("seatalert", "seat_alert"):
            if clear or value.lower() == "off":
                w.seat_alert = 0
            elif value.isdigit() and int(value) >= 1:
                w.seat_alert = int(value)
            else:
                return "Use a number (alert when seats rise by that many) or 'off'."
        else:
            return "Field must be languages, formats, dates, times, seats or seatalert."
        return self._changed(f"Watch {n} updated.\n{describe(n, w)}")

    def cmd_add(self, rest):
        movie, sep, city = rest.partition(" @ ")
        if not sep and "@" in rest:
            movie, _, city = rest.partition("@")
        movie, city = movie.strip(), city.strip()
        if not city and self.store.watches:
            city = self.store.watches[0].city
        if not movie or not city:
            return "Usage: /add <movie name> @ <city>   e.g. /add Dune Part Three @ chennai"
        names = {w.name for w in self.store.watches}
        name, k = f"{movie} - {city}", 2
        while name in names:
            name, k = f"{movie} - {city} ({k})", k + 1
        providers = self.store.watches[0].providers if self.store.watches else ["district"]
        self.store.watches.append(Watch(name=name, movie=movie, city=city, providers=list(providers)))
        return self._changed(f"Now watching '{movie}' in {city} (all theatres). "
                             f"Shows already on sale won't be re-sent. Use /theatre add {len(self.store.watches)} <name> to narrow it.")

    def cmd_remove(self, rest):
        r = self._watch(rest or None)
        if isinstance(r, str):
            return r
        n, w = r
        self.store.watches.pop(n - 1)
        return self._changed(f"Stopped watching '{w.movie}'.")

    def cmd_pause(self, rest):
        self.store.paused = True
        return self._changed("Paused. Send /resume to start again.")

    def cmd_resume(self, rest):
        self.store.paused = False
        return self._changed("Resumed.")

    def cmd_check(self, rest):
        self.wake()
        return "Checking now..."

    def cmd_interval(self, rest):
        if not rest.isdigit() or int(rest) < 30:
            return "Give seconds, 30 or more (e.g. /interval 60). Faster checks risk getting blocked."
        self.store.interval = int(rest)
        return self._changed(f"Checking every {rest}s.")


class TelegramBot(threading.Thread):
    """Long-polls Telegram and answers commands, only from your own chat."""

    def __init__(self, token: str, chat_id: str, commands: Commands):
        super().__init__(daemon=True, name="telegram-bot")
        self.api = f"https://api.telegram.org/bot{token}"
        self.chat_id, self.commands = str(chat_id), commands
        self.offset = 0

    def _call(self, method: str, **payload):
        # `timeout` inside the payload is Telegram's long-poll wait; the HTTP timeout is separate
        r = httpx.post(f"{self.api}/{method}", json=payload, timeout=payload.get("timeout", 0) + 20)
        if r.status_code != 200:                        # the URL contains the token: report the code only
            raise RuntimeError(f"Telegram {method} failed (HTTP {r.status_code})")
        return r.json()["result"]

    def reply(self, text: str) -> None:
        for i in range(0, len(text), 3800):
            self._call("sendMessage", chat_id=self.chat_id, text=text[i:i + 3800])

    def run(self) -> None:
        try:
            self._call("setMyCommands", commands=[{"command": c, "description": d} for c, d in COMMANDS])
            old = self._call("getUpdates", offset=-1, timeout=0)   # skip anything sent while we were off
            if old:
                self.offset = old[-1]["update_id"] + 1
        except Exception as e:
            log.warning("bot startup: %s", type(e).__name__)
        while True:
            try:
                for u in self._call("getUpdates", timeout=40, offset=self.offset, allowed_updates=["message"]):
                    self.offset = u["update_id"] + 1
                    m = u.get("message") or {}
                    if str(m.get("chat", {}).get("id")) != self.chat_id:
                        continue                                   # ignore strangers completely
                    if m.get("text"):
                        self.reply(self.commands.handle(m["text"]))
            except Exception as e:                                 # network blip: never print the URL (has token)
                log.warning("bot poll error: %s", type(e).__name__)
                time.sleep(5)
