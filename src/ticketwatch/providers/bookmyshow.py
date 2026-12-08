from __future__ import annotations

import re
from datetime import date

import httpx

from ..http import FetchError, get_text
from ..models import ProviderResult, Show, Watch, slugify
from .base import Provider, extract_json_after, walk

BASE = "https://in.bookmyshow.com"
STATE_RE = re.compile(r"__INITIAL_STATE__\s*=\s*")
MOVIE_LINK_RE = re.compile(r"/movies/[a-z0-9-]+/([a-z0-9-]+)/(ET\d+)")
# availStatus on BookMyShow: 0 = sold out / closed, 1 = available, 2 = fast filling, 3 = almost full
SOLD_OUT = {"0"}


def find_movie_events(explore_html: str, movie: str) -> dict[str, str]:
    """{event_code: slug} for every link on the city's explore page that matches `movie`."""
    want = slugify(movie)
    found: dict[str, str] = {}
    for slug, code in MOVIE_LINK_RE.findall(explore_html):
        if slug.startswith(want):
            found[code] = slug
    return found


def parse_variants(state: dict) -> dict[str, tuple[str, str]]:
    """Other formats/languages of the same movie: {event_code: (slug, language)}."""
    out: dict[str, tuple[str, str]] = {}
    for d in walk(state):
        if "eventCode" in d and "eventUrl" in d:
            out[d["eventCode"]] = (d["eventUrl"], str(d.get("language", "")))
    return out


def parse_date_codes(state: dict) -> list[str]:
    seen: list[str] = []
    for d in walk(state):
        code = d.get("dateCode")
        if isinstance(code, str) and re.fullmatch(r"\d{8}", code) and code not in seen:
            seen.append(code)
    return sorted(seen)


def parse_shows(state: dict, *, label: str, language: str, page_url: str) -> list[Show]:
    shows: dict[str, Show] = {}
    for card in walk(state):
        sections = card.get("showtimesSections")
        venue = (card.get("additionalData") or {}).get("venueName") if isinstance(card.get("additionalData"), dict) else None
        if not sections or not venue:
            continue
        for sec in sections:
            for st in sec.get("showtimes", []):
                ad = st.get("additionalData", {})
                code = str(ad.get("showDateCode", ""))
                if len(code) != 8 or not ad.get("showTime"):
                    continue
                show = Show(
                    provider="bookmyshow", theatre=venue,
                    date=f"{code[:4]}-{code[4:6]}-{code[6:]}", time=ad["showTime"],
                    url=page_url, language=language, label=label,
                    format=str(ad.get("attributes", "")),
                    bookable=str(ad.get("availStatus", "1")) not in SOLD_OUT,
                )
                shows[show.key] = show
    return list(shows.values())


class BookMyShow(Provider):
    name = "bookmyshow"

    def fetch(self, client: httpx.Client, watch: Watch) -> ProviderResult:
        res = ProviderResult(self.name)
        city = slugify(watch.city)

        if "bookmyshow" in watch.urls:
            m = re.search(r"/movies/[a-z0-9-]+/([a-z0-9-]+)/buytickets/(ET\d+)", watch.urls["bookmyshow"])
            if not m:
                raise FetchError("urls.bookmyshow must look like .../movies/<city>/<slug>/buytickets/ET00000000/...")
            start = {m.group(2): m.group(1)}
        else:
            html = get_text(client, f"{BASE}/explore/movies-{city}")
            start = find_movie_events(html, watch.movie)
            if not start:
                res.note = f"'{watch.movie}' is not listed on BookMyShow for {watch.city} yet"
                return res

        queue = list(start.items())
        variants: dict[str, tuple[str, str]] = {}
        fetched: set[tuple[str, str]] = set()
        today = date.today().strftime("%Y%m%d")
        pages = 0

        while queue and pages < 25:
            code, slug = queue.pop(0)
            lang = variants.get(code, ("", ""))[1]
            dates = [today]
            while dates and pages < 25:
                d = dates.pop(0)
                if (code, d) in fetched:
                    continue
                fetched.add((code, d))
                url = f"{BASE}/movies/{city}/{slug}/buytickets/{code}/{d}"
                try:
                    html = get_text(client, url)
                except FetchError:
                    if d == today and not res.shows:
                        raise
                    continue
                pages += 1
                state = extract_json_after(html, STATE_RE)
                if not isinstance(state, dict):
                    continue
                res.shows += parse_shows(state, label=slug, language=lang, page_url=url)
                for c, (s, l) in parse_variants(state).items():
                    if c not in variants and c not in dict(queue) and all(c != k for k, _ in fetched):
                        variants[c] = (s, l)
                        queue.append((c, s))
                for dc in parse_date_codes(state)[: watch.max_dates]:
                    if (code, dc) not in fetched:
                        dates.append(dc)
        # de-duplicate across pages
        res.shows = list({s.key: s for s in res.shows}.values())
        if not res.shows:
            res.note = "movie page found but no showtimes are open yet"
        return res
