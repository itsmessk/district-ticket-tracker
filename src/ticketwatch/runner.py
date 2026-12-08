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
                + (f" - {s.seats} seats" if s.seats is not None else "")
                for s in sorted(ss, key=lambda x: _clock(x.time)))
            lines.append(f"  {d}: {times}"[:600])
        blocks.append(lines)
    # pack theatre blocks into messages that stay under the chat app's size limit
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
    return [Message(f"Tickets open: {watch.movie}" + (f" ({i}/{total})" if total > 1 else ""), c, url=new[0].url)
            for i, c in enumerate(chunks, 1)]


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
        new = [s for s in shows if not state.was_available(skey(s))]
        log.info("[%s] %d matching shows, %d new", watch.name, len(shows), len(new))
        if baseline:   # remember what is already on sale, tell nobody
            for s in new:
                state.mark(skey(s), True)
        elif new and all([_deliver(notifiers, m, dry_run) for m in format_messages(watch, new)]):
            sent += 1
            if not dry_run:
                for s in new:
                    state.mark(skey(s), True)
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


def run_loop(cfg: Config, state_path: str) -> None:
    notifiers = [build_notifier(n) for n in cfg.notifiers]
    s = cfg.settings
    log.info("Watching %d movie(s) every ~%ds", len(cfg.watches), s.interval_seconds)
    first_start = not Path(state_path).exists()
    with make_client() as client:
        while True:
            try:
                # With no saved state, everything currently on sale would look "new" and flood
                # you with alerts. Record it silently first; only later shows alert.
                run_once(cfg, notifiers, State(state_path), client, baseline=first_start)
                first_start = False
            except Exception:
                log.exception("cycle failed")
            time.sleep(s.interval_seconds + random.uniform(0, s.jitter_seconds))
