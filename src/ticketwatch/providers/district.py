from __future__ import annotations

import json
import re

import httpx

from ..http import FetchError, get_text
from ..models import ProviderResult, Show, Watch, slugify
from .base import Provider, walk

BASE = "https://www.district.in"
NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
MOVIE_LINK_RE = re.compile(r"/movies/([a-z0-9-]+?)-movie-tickets(?:-in-[a-z0-9-]+?)?-(MV\d+)")
FROMDATE_RE = re.compile(r"fromdate=(\d{4}-\d{2}-\d{2})")


def find_movie(listing_html: str, movie: str) -> tuple[str, str] | None:
    """(slug, MV-id) of the first listed movie whose slug starts with the movie name."""
    want = slugify(movie)
    for slug, mv in MOVIE_LINK_RE.findall(listing_html):
        if slug.startswith(want):
            return slug, mv
    return None


def parse_next_data(html: str) -> dict | None:
    m = NEXT_DATA_RE.search(html)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError:
        return None


def parse_shows(data: dict, *, page_url: str) -> list[Show]:
    shows: dict[str, Show] = {}
    for cinema in walk(data):
        info, sessions = cinema.get("cinemaInfo"), cinema.get("sessions")
        if not isinstance(info, dict) or not isinstance(sessions, list):
            continue
        for s in sessions:
            if not isinstance(s, dict) or "showDate" not in s:
                continue
            avail = s.get("avail")
            areas, seen = [], {}
            for a in s.get("areas") or []:
                if isinstance(a, dict) and isinstance(a.get("sAvail"), int):
                    label = str(a.get("label") or a.get("code") or "?")
                    seen[label] = seen.get(label, 0) + 1
                    if seen[label] > 1:
                        label += f" #{seen[label]}"
                    areas.append((label, a["sAvail"], int(a.get("sTotal") or 0)))
            show = Show(
                provider="district", theatre=info.get("name", ""),
                date=s["showDate"], time=s.get("showTimeText", ""),
                url=page_url, language=str(s.get("lang", "")),
                format=str(s.get("scrnFmt", "")), label=str(s.get("audi", "")),
                seats=avail if isinstance(avail, int) else None,
                bookable=not (avail == 0), areas=tuple(areas),
            )
            shows[show.key] = show
    return list(shows.values())


class District(Provider):
    name = "district"

    def fetch(self, client: httpx.Client, watch: Watch) -> ProviderResult:
        res = ProviderResult(self.name)
        city = slugify(watch.city)

        if "district" in watch.urls:
            base_url = watch.urls["district"].split("?")[0]
        else:
            found = find_movie(get_text(client, f"{BASE}/movies/"), watch.movie)
            if not found:
                res.note = f"'{watch.movie}' is not listed on District yet"
                return res
            slug, mv = found
            base_url = f"{BASE}/movies/{slug}-movie-tickets-in-{city}-{mv}"

        html = get_text(client, base_url)
        pending, done = [], set()
        while True:
            data = parse_next_data(html)
            if data is not None:
                res.shows += parse_shows(data, page_url=base_url)
                for d in FROMDATE_RE.findall(html):
                    if d not in done and d not in pending:
                        pending.append(d)
            if not pending or len(done) >= watch.max_dates:
                break
            d = pending.pop(0)
            done.add(d)
            try:
                html = get_text(client, f"{base_url}?fromdate={d}")
            except FetchError:
                continue
        res.shows = list({s.key: s for s in res.shows}.values())
        if not res.shows:
            res.note = "movie page found but no showtimes are open yet"
        return res
