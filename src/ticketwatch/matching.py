from __future__ import annotations

from .models import Show, Watch, norm


def _contains_words(haystack: str, needle: str) -> bool:
    """True if every word of `needle` appears in `haystack` (order-insensitive)."""
    h = norm(haystack)
    return all(w in h.split() or w in h for w in norm(needle).split())


def parse_window(text: str) -> tuple[int, int] | None:
    """"18:00-23:30" -> (minutes from midnight start, end). A window like 22:00-01:00 wraps past midnight."""
    import re
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*", text)
    if not m:
        return None
    h1, m1, h2, m2 = (int(x) for x in m.groups())
    if h1 > 23 or h2 > 23 or m1 > 59 or m2 > 59:
        return None
    return h1 * 60 + m1, h2 * 60 + m2


def in_window(show_time: str, window: str) -> bool:
    """True if a show time like '09:55 PM' falls inside the window. Unreadable times are let through."""
    from .formatting import clock
    w = parse_window(window)
    h, m = clock(show_time)
    if w is None or h == 99:
        return True
    t, (a, b) = h * 60 + m, w
    return a <= t <= b if a <= b else (t >= a or t <= b)


def theatre_matches(show: Show, theatres: list[str]) -> bool:
    return not theatres or any(_contains_words(show.theatre, t) for t in theatres)


def matches(show: Show, watch: Watch) -> bool:
    if not show.bookable:
        return False
    if show.seats is not None and show.seats < watch.min_seats:
        return False
    if not theatre_matches(show, watch.theatres):
        return False
    if watch.dates and show.date not in watch.dates:
        return False
    if watch.times and not in_window(show.time, watch.times):
        return False
    text = f"{show.language} {show.format} {show.label}"
    if watch.languages and not any(_contains_words(text, x) for x in watch.languages):
        return False
    if watch.formats and not any(_contains_words(text, x) for x in watch.formats):
        return False
    return True
