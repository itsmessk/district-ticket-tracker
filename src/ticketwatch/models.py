from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def norm(text: str) -> str:
    """Lowercase and strip punctuation, so 'PVR: Palazzo' matches 'pvr palazzo'."""
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


@dataclass(frozen=True)
class Show:
    provider: str          # "bookmyshow" | "district" | ...
    theatre: str
    date: str              # ISO date, YYYY-MM-DD
    time: str              # "09:55 AM"
    url: str               # where to book
    language: str = ""
    format: str = ""       # "IMAX 3D", "2D", ...
    label: str = ""        # free text used for language/format filtering
    seats: int | None = None   # seats left, None if the site does not say
    bookable: bool = True      # False when sold out / closed
    areas: tuple = ()          # ((tier label, seats left, tier capacity), ...) when the site reports tiers

    @property
    def key(self) -> str:
        return "|".join([self.provider, norm(self.theatre), self.date, self.time,
                         norm(self.language), norm(self.format), norm(self.label)])


@dataclass
class Watch:
    name: str
    movie: str
    city: str
    providers: list[str] = field(default_factory=lambda: ["bookmyshow", "district"])
    theatres: list[str] = field(default_factory=list)    # empty = any theatre
    dates: list[str] = field(default_factory=list)       # YYYY-MM-DD, empty = any date
    languages: list[str] = field(default_factory=list)
    formats: list[str] = field(default_factory=list)
    min_seats: int = 1
    urls: dict[str, str] = field(default_factory=dict)   # optional direct page per provider
    times: str = ""          # showtime window like "18:00-23:30" (24h); empty = any time
    max_dates: int = 7                                    # how many dates to scan per run
    seat_alert: int = 5     # alert when a show's seats (or one price tier) rise by this many; 0 = off


@dataclass
class ProviderResult:
    provider: str
    shows: list[Show] = field(default_factory=list)
    note: str = ""    # e.g. "movie not listed yet"
