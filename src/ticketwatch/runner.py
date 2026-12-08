from __future__ import annotations

import logging
from pathlib import Path
import random
import time
from collections import defaultdict

import httpx

from .config import Config
from .http import make_client
from .matching import matches
from .models import Show, Watch
from .notifiers import Message, Notifier, build_notifier
from .providers import get_provider
from .seats import Release, detect, snapshot
from .state import State

log = logging.getLogger("ticketwatch")


def collect(client: httpx.Client, watch: Watch, state: State,
            notify_failure) -> tuple[list[Show], list[str], set[str]]:
    """Fetch all providers for a watch. Returns (matching shows, notes, providers that answered)."""
    shows: list[Show] = []
    notes: list[str] = []
    ok: set[str] = set()
    for pname in watch.providers:
        fkey = f"{watch.name}|{pname}"
        try:
            res = get_provider(pname).fetch(client, watch)
        except Exception as e:  # network, blocked IP, site layout changed ...
            n = state.failures(fkey) + 1
            state.set_failures(fkey, n)
            log.warning("[%s] %s failed (%d in a row): %s", watch.name, pname, n, e)
            notes.append(f"{pname}: error ({e})")
            notify_failure(watch, pname, n, str(e))
            continue
        state.set_failures(fkey, 0)
        ok.add(pname)
        if res.note:
            notes.append(f"{pname}: {res.note}")
        shows += [s for s in res.shows if matches(s, watch)]
    return shows, notes, ok


def _clock(t: str) -> tuple[int, int]:
    """'01:20 PM' -> (13, 20) so times sort chronologically."""
    try:
        hm, ap = t.split()
        h, m = (int(x) for x in hm.split(":"))
        return (h % 12 + (12 if ap.upper() == "PM" else 0), m)
    except ValueError:
        return (99, 0)


def _seats_text(s: Show) -> str:
    """' - 40 seats (BUDGET 12, ELITE 28)' / ' - 40 seats' / ''"""
    if s.seats is None and not s.areas:
        return ""
    total = s.seats if s.seats is not None else sum(a for _, a, _ in s.areas)
    tiers = f" ({', '.join(f'{l} {a}' for l, a, _ in s.areas)})" if s.areas else ""
    return f" - {total} seats{tiers}"


def format_messages(watch: Watch, new: list[Show], limit: int = 3000) -> list[Message]:
    by_theatre: dict[tuple[str, str], list[Show]] = defaultdict(list)
    for s in new:
        by_theatre[(s.theatre, s.provider)].append(s)
    blocks: list[list[str]] = []
    for (theatre, provider), items in sorted(by_theatre.items()):
        lines = [f"{theatre} [{provider}]"]
        by_date: dict[str, list[Show]] = defaultdict(list)
        for s in items:
            by_date[s.date].append(s)
        for d, ss in sorted(by_date.items()):
            times = ", ".join(
                f"{s.time}" + (f" {s.format}" if s.format and s.format != s.label else "")
                + (f" ({s.language})" if s.language else "")
                + _seats_text(s)
                for s in sorted(ss, key=lambda x: _clock(x.time)))
            lines.append(f"  {d}: {times}"[:600])
        blocks.append(lines)
    return _pack(f"Tickets open: {watch.movie}", blocks, new[0].url, limit)


def _pack(title: str, blocks: list[list[str]], url: str, limit: int = 3000) -> list[Message]:
    """Pack per-theatre blocks into messages that stay under the chat app's size limit."""
    chunks: list[list[str]] = [[]]
    size = 0
    for b in blocks:
        n = sum(len(x) + 1 for x in b)
        if chunks[-1] and size + n > limit:
            chunks.append([])
            size = 0
        chunks[-1] += b
        size += n
    total = len(chunks)
    return [Message(title + (f" ({i}/{total})" if total > 1 else ""), c, url=url)
            for i, c in enumerate(chunks, 1)]


def format_releases(watch: Watch, items: list[tuple[Show, Release]]) -> list[Message]:
    by_theatre: dict[tuple[str, str], list[tuple[Show, Release]]] = defaultdict(list)
    for s, r in items:
        by_theatre[(s.theatre, s.provider)].append((s, r))
    blocks = []
    for (theatre, provider), rows in sorted(by_theatre.items()):
        lines = [f"{theatre} [{provider}]"]
        for s, r in sorted(rows, key=lambda x: (x[0].date, _clock(x[0].time))):
            what = " ".join(x for x in (s.format if s.format != s.label else "", f"({s.language})" if s.language else "") if x)
            lines.append(f"  {s.date} {s.time} {what}: {r.text(s)}"[:500])
        blocks.append(lines)
    return _pack(f"Seats released: {watch.movie}", blocks, items[0][0].url)


def run_once(cfg: Config, notifiers: list[Notifier], state: State, client: httpx.Client | None = None,
             dry_run: bool = False, baseline: bool = False) -> int:
    """One pass over all watches. Returns number of alerts sent."""
    client = client or make_client()
    sent = 0

    def notify_failure(watch: Watch, provider: str, n: int, err: str) -> None:
        if n == cfg.settings.alert_after_failures:   # alert once, not every cycle
            _deliver(notifiers, Message(
                f"ticketwatch: {provider} keeps failing",
                [f"Watch: {watch.name}", f"Last error: {err[:300]}",
                 "The site may be blocking this server or changed its layout."]), dry_run)

    for watch in cfg.watches:
        shows, notes, ok = collect(client, watch, state, notify_failure)
        for n in notes:
            log.info("[%s] %s", watch.name, n)
        skey = lambda s: f"{watch.name}#{s.key}"   # state is scoped per watch
        first_look = not state.is_known(watch.name)
        if ok:
            state.set_known(watch.name)
        quiet = baseline or first_look   # a brand-new watch records what's on sale instead of flooding you
        new = [s for s in shows if not state.was_available(skey(s))]
        log.info("[%s] %d matching shows, %d new", watch.name, len(shows), len(new))
        if quiet:   # remember what is already on sale, tell nobody
            for s in new:
                state.mark(skey(s), True)
            if first_look and ok and not baseline and not dry_run:
                _deliver(notifiers, Message(
                    f"Now watching: {watch.movie} ({watch.city})",
                    [f"{len(shows)} matching shows are already on sale; I won't re-send those.",
                     "You'll be alerted about anything new."]), dry_run)
        elif new and all([_deliver(notifiers, m, dry_run) for m in format_messages(watch, new)]):
            sent += 1
            if not dry_run:
                for s in new:
                    state.mark(skey(s), True)
        if not dry_run:
            sent += _seat_releases(watch, shows, {skey(s) for s in new}, skey, state, notifiers, quiet)
        # A show that vanished (sold out / closed) is re-announced if it comes back.
        # Only reset keys of providers that answered this run, so an outage never wipes state.
        if not dry_run:
            current = {skey(s) for s in shows}
            prefix = f"{watch.name}#"
            for key, info in list(state.data["shows"].items()):
                if (info.get("avail") and key.startswith(prefix) and key not in current
                        and key[len(prefix):].split("|", 1)[0] in ok):
                    state.mark(key, False)
    if not dry_run:
        state.save()
    return sent


def _seat_releases(watch: Watch, shows: list[Show], new_keys: set[str], skey, state: State,
                   notifiers: list[Notifier], quiet: bool) -> int:
    """Alert when seats (or a whole price tier) were released on shows already on sale."""
    found: list[tuple[Show, Release]] = []
    pending: list[tuple[str, dict]] = []
    for s in shows:
        k = skey(s)
        if k in new_keys:                      # just announced (or recorded): start tracking from now
            if state.was_available(k):
                state.set_seat_ref(k, snapshot(s))
            continue
        rel, ref = detect(state.seat_ref(k), s, watch.seat_alert)
        if rel and not quiet:
            found.append((s, rel))
            pending.append((k, ref))           # commit only if the alert is actually delivered
        else:
            state.set_seat_ref(k, ref)
    if found and all([_deliver(notifiers, m, False) for m in format_releases(watch, found)]):
        for k, ref in pending:
            state.set_seat_ref(k, ref)
        return 1
    return 0


def _deliver(notifiers: list[Notifier], msg: Message, dry_run: bool) -> bool:
    if dry_run:
        print(msg.text())
        return True
    ok = False
    for n in notifiers:
        try:
            n.send(msg)
            ok = True
        except Exception as e:
            log.error("notifier %s failed: %s", n.name, e)
    return ok


def lookup_theatres(watch: Watch) -> list[str]:
    """Theatres currently listing the watch's movie (ignores the theatre filter)."""
    names: set[str] = set()
    with make_client() as client:
        for p in watch.providers:
            try:
                names |= {sh.theatre for sh in get_provider(p).fetch(client, watch).shows}
            except Exception as e:
                log.warning("theatre lookup via %s failed: %s", p, e)
    return sorted(names)


def run_loop(cfg: Config, state_path: str) -> None:
    import os
    import threading
    from dataclasses import replace

    from .bot import Commands, TelegramBot
    from .runtime import RuntimeStore

    notifiers = [build_notifier(n) for n in cfg.notifiers]
    store = RuntimeStore(str(Path(state_path).with_name("runtime.json")), cfg.watches)
    wake = threading.Event()

    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if token and chat and any(n.get("type") == "telegram" for n in cfg.notifiers):
        cmds = Commands(store, wake.set, lookup_theatres, cfg.settings.interval_seconds)
        TelegramBot(token, chat, cmds).start()
        log.info("Telegram command bot started (send /help to your bot)")

    first_start = not Path(state_path).exists()
    with make_client() as client:
        while True:
            watches, paused, interval = store.snapshot()
            s = replace(cfg.settings, interval_seconds=interval or cfg.settings.interval_seconds)
            if not paused and watches:
                try:
                    # With no saved state, everything on sale would look "new"; record it silently.
                    run_once(replace(cfg, settings=s, watches=watches), notifiers, State(state_path), client,
                             baseline=first_start)
                    first_start = False
                except Exception:
                    log.exception("cycle failed")
            wake.wait(s.interval_seconds + random.uniform(0, s.jitter_seconds))
            wake.clear()
