"""Turns shows into alert messages: one table per theatre, language and format in their own columns."""
from __future__ import annotations

import html
from collections import defaultdict
from datetime import datetime

from .models import Show, Watch
from .notifiers.base import Message
from .seats import Release

NL = "\n"


def clock(t: str) -> tuple[int, int]:
    """'01:20 PM' -> (13, 20) so times sort chronologically."""
    try:
        hm, ap = t.split()
        h, m = (int(x) for x in hm.split(":"))
        return (h % 12 + (12 if ap.upper() == "PM" else 0), m)
    except ValueError:
        return (99, 0)


def short_date(iso: str) -> str:
    try:
        return datetime.strptime(iso, "%Y-%m-%d").strftime("%a %d %b")    # Thu 17 Dec
    except ValueError:
        return iso


def short_format(f: str) -> str:
    """'MS INFINITY VISION 3D' -> 'Infinity 3D' so the table fits a phone screen."""
    f = " ".join(f.split())
    return f.upper().replace("MS INFINITY VISION", "Infinity").strip() if "INFINITY" in f.upper() else f


def table(header: list[str], rows: list[tuple[str, list[str], list[str]]]) -> list[str]:
    """Compact table. rows = (date heading, cells, detail lines printed under the row)."""
    widths = [max(len(c) for c in col) for col in zip(header, *[cells for _, cells, _ in rows])]

    def fmt(cells: list[str]) -> str:
        return "  ".join(c.ljust(w) for c, w in zip(cells, widths)).rstrip()

    out = [fmt(header)]
    last = None
    for day, cells, details in rows:
        if day != last:
            out.append(day)
            last = day
        out.append(fmt(cells))
        out += ["  " + d for d in details]
    return out


class Block:
    """One theatre's section: plain text for simple notifiers, HTML (<pre> table) for Telegram."""

    def __init__(self, theatre: str, provider: str, table_lines: list[str]):
        head = f"{theatre} [{provider}]"
        self.plain = [head, *table_lines]
        self.rich = f"<b>{html.escape(head)}</b>{NL}<pre>{html.escape(NL.join(table_lines))}</pre>"
        self.size = max(sum(len(x) + 1 for x in self.plain), len(self.rich) + 2)   # HTML escaping makes it longer


def pack(title: str, blocks: list[Block], url: str, limit: int = 3000) -> list[Message]:
    """Pack theatre blocks into messages that stay under the chat app's size limit."""
    chunks: list[list[Block]] = [[]]
    size = 0
    for b in blocks:
        if chunks[-1] and size + b.size > limit:
            chunks.append([])
            size = 0
        chunks[-1].append(b)
        size += b.size
    n = len(chunks)
    return [
        Message(title + (f" ({i}/{n})" if n > 1 else ""),
                [x for b in c for x in b.plain], url=url, rich=(NL * 2).join(b.rich for b in c))
        for i, c in enumerate(chunks, 1)
    ]


def _tiers(s: Show) -> str:
    return "  ".join(f"{label} {avail}" for label, avail, _ in s.areas) if s.areas else ""


def _seats(s: Show) -> str:
    if s.seats is not None:
        return str(s.seats)
    return str(sum(a for _, a, _ in s.areas)) if s.areas else "?"


def _by_theatre(items):
    grouped = defaultdict(list)
    for it in items:
        s = it[0] if isinstance(it, tuple) else it
        grouped[(s.theatre, s.provider)].append(it)
    return sorted(grouped.items())


def _lines(entries) -> list[str]:
    """entries = (show, [detail lines]); grouped as Lang/Format, then date, then one line per time."""
    out, last_lf, last_day = [], None, None
    for s, details in sorted(entries, key=lambda e: (e[0].language, e[0].format, e[0].date, clock(e[0].time))):
        lf = (s.language or "-", short_format(s.format) or "-")
        if lf != last_lf:
            out.append(f"Lang: {lf[0]} | {lf[1]}")
            last_lf, last_day = lf, None
        if s.date != last_day:
            out.append(f"  {short_date(s.date)}")
            last_day = s.date
        first, *rest = details
        out.append(f"    {s.time}  {first}")
        out += [f"       {d}" for d in rest]
    return out


def format_new(watch: Watch, new: list[Show], limit: int = 3000) -> list[Message]:
    blocks = []
    for (theatre, provider), shows in _by_theatre(new):
        entries = []
        for s in shows:
            tiers = _tiers(s)
            entries.append((s, [f"{_seats(s)} seats"] + ([tiers] if tiers else [])))
        blocks.append(Block(theatre, provider, _lines(entries)))
    return pack(f"Tickets open: {watch.movie}", blocks, new[0].url, limit)


def format_releases(watch: Watch, items: list[tuple[Show, Release]]) -> list[Message]:
    blocks = []
    for (theatre, provider), rows_in in _by_theatre(items):
        entries = []
        for s, r in rows_in:
            changed = {label for label, _, _ in r.tiers}
            change = ", ".join(f"{label} {a}->{b}" for label, a, b in r.tiers)
            if r.total:
                change += (" | " if change else "") + f"total {r.total[0]}->{r.total[1]}"
            rest = "  ".join(f"{label} {a}" for label, a, _ in s.areas if label not in changed)
            entries.append((s, ["released: " + change] + (["now: " + rest] if rest else [])))
        blocks.append(Block(theatre, provider, _lines(entries)))
    return pack(f"Seats released: {watch.movie}", blocks, items[0][0].url)
