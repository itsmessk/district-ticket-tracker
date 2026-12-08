from __future__ import annotations

from .models import Show, Watch, norm


def _contains_words(haystack: str, needle: str) -> bool:
    """True if every word of `needle` appears in `haystack` (order-insensitive)."""
    h = norm(haystack)
    return all(w in h.split() or w in h for w in norm(needle).split())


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
    text = f"{show.language} {show.format} {show.label}"
    if watch.languages and not any(_contains_words(text, x) for x in watch.languages):
        return False
    if watch.formats and not any(_contains_words(text, x) for x in watch.formats):
        return False
    return True
