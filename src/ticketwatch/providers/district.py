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


def parse_groups(data: dict) -> dict[str, str]:
    """{group id: language}. District lists each language/format of a movie as its own group
    and the page only returns sessions for ONE group (the default), so every group must be fetched."""
    out: dict[str, str] = {}
    for d in walk(data):
        gid = d.get("fmtGrpId")
        if isinstance(gid, str) and gid and isinstance(d.get("language"), str):
            out[gid] = d["language"]
    return out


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

        def load(url: str) -> tuple[list[Show], dict | None, str]:
            html = get_text(client, url)
            data = parse_next_data(html)
            return (parse_shows(data, page_url=base_url) if data else []), data, html

        shows, data, html = load(base_url)                    # default group, default date
        res.shows += shows
        groups = parse_groups(data) if data else {}
        all_dates = list(dict.fromkeys(FROMDATE_RE.findall(html)))   # only the main page lists the dates

        # every language/format group, each on its default date, then on every other open date
        for gid in groups:
            try:
                g_shows, _, _ = load(f"{base_url}?frmtid={gid}")
            except FetchError:
                continue
            res.shows += g_shows
            have = {s.date for s in g_shows}
            dates = [d for d in all_dates if d not in have]
            for d in dates[: max(watch.max_dates - 1, 0)]:
                try:
                    res.shows += load(f"{base_url}?frmtid={gid}&fromdate={d}")[0]
                except FetchError:
                    continue
        if not groups:                                         # page without groups: just walk the dates
            have = {s.date for s in shows}
            for d in [d for d in all_dates if d not in have][: max(watch.max_dates - 1, 0)]:
                try:
                    res.shows += load(f"{base_url}?fromdate={d}")[0]
                except FetchError:
                    continue
        res.shows = list({s.key: s for s in res.shows}.values())
        if not res.shows:
            res.note = "movie page found but no showtimes are open yet"
        return res
