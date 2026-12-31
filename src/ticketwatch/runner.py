from __future__ import annotations

import logging
from pathlib import Path
import random
import time
from collections import defaultdict

import httpx

from .config import Config
from .formatting import format_new as format_messages, format_releases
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


def run_once(cfg: Config, notifiers: list[Notifier], state: State, client: httpx.Client | None = None,
             dry_run: bool = False, baseline: bool = False, report: list | None = None) -> int:
    """One pass over all watches. Returns number of alerts sent.
    If `report` is a list, one status dict per watch is appended (used for the daily heartbeat)."""
    client = client or make_client()
    sent = 0
    migrating = state.data.get("schema", 1) < state.SCHEMA and not baseline
    migrated: dict[str, int] = {}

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
        if report is not None:
            report.append({"watch": watch.name, "movie": watch.movie, "shows": len(shows),
                           "failed": [p for p in watch.providers if p not in ok]})
        skey = lambda s: f"{watch.name}#{s.key}"   # state is scoped per watch
        first_look = not state.is_known(watch.name)
        if ok:
            state.set_known(watch.name)
        quiet = baseline or first_look or migrating   # a brand-new watch records what's on sale instead of flooding you
        new = [s for s in shows if not state.was_available(skey(s))]
        log.info("[%s] %d matching shows, %d new", watch.name, len(shows), len(new))
        if quiet:   # remember what is already on sale, tell nobody
            for s in new:
                state.mark(skey(s), True)
            if migrating and ok and not first_look:
                for s in new:
                    migrated[s.language or "?"] = migrated.get(s.language or "?", 0) + 1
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
    if migrating and not dry_run:
        state.data["schema"] = state.SCHEMA
        if migrated:
            _deliver(notifiers, Message(
                "ticketwatch upgraded: now scanning every language",
                ["Shows already on sale that I had not seen before (not re-sent):",
                 ", ".join(f"{lang} {n}" for lang, n in sorted(migrated.items())),
                 "Anything new from here on will alert. Send /shows to see what's on sale now."]), dry_run)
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


def heartbeat_due(state: State, hours: float, now: float | None = None) -> bool:
    """True when it is time for a "still watching" message. The first call only starts the clock."""
    if hours <= 0:
        return False
    now = time.time() if now is None else now
    last = state.data.get("heartbeat")
    if last is None:
        state.data["heartbeat"] = now
        return False
    return now - float(last) >= hours * 3600


def heartbeat_message(report: list[dict], paused: bool, interval: int) -> Message:
    lines = ["Paused (send /resume to continue)." if paused else f"Checking every {interval}s."]
    for r in report:
        bad = f"  WARNING: {', '.join(r['failed'])} failing" if r["failed"] else ""
        lines.append(f"- {r['movie']}: {r['shows']} matching shows on sale{bad}")
    lines.append("No message from me for a day means I have stopped.")
    return Message("ticketwatch: still watching", lines)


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


def lookup_shows(watch: Watch) -> list[str]:
    """Plain-text tables of every show currently on sale that matches the watch's filters."""
    shows: list[Show] = []
    with make_client() as client:
        for p in watch.providers:
            try:
                shows += [s for s in get_provider(p).fetch(client, watch).shows if matches(s, watch)]
            except Exception as e:
                log.warning("shows lookup via %s failed: %s", p, e)
    return [m.text() for m in format_messages(watch, shows)] if shows else []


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
        cmds = Commands(store, wake.set, lookup_theatres, cfg.settings.interval_seconds, lookup_shows)
        TelegramBot(token, chat, cmds).start()
        log.info("Telegram command bot started (send /help to your bot)")

    first_start = not Path(state_path).exists()
    with make_client() as client:
        while True:
            watches, paused, interval = store.snapshot()
            s = replace(cfg.settings, interval_seconds=interval or cfg.settings.interval_seconds)
            report: list[dict] = []
            st = State(state_path)
            if not paused and watches:
                try:
                    # With no saved state, everything on sale would look "new"; record it silently.
                    run_once(replace(cfg, settings=s, watches=watches), notifiers, st, client,
                             baseline=first_start, report=report)
                    first_start = False
                except Exception:
                    log.exception("cycle failed")
            try:
                if heartbeat_due(st, cfg.settings.heartbeat_hours):
                    if _deliver(notifiers, heartbeat_message(report, paused, s.interval_seconds), False):
                        st.data["heartbeat"] = time.time()
                st.save()
            except Exception:
                log.exception("heartbeat failed")
            wake.wait(s.interval_seconds + random.uniform(0, s.jitter_seconds))
            wake.clear()
