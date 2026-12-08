from __future__ import annotations

import time

import httpx

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


class FetchError(RuntimeError):
    pass


def make_client() -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": UA, "Accept-Language": "en-IN,en;q=0.9",
                 "Accept": "text/html,application/xhtml+xml"},
        timeout=20, follow_redirects=True,
    )


def get_text(client: httpx.Client, url: str, retries: int = 2) -> str:
    last = ""
    for attempt in range(retries + 1):
        try:
            r = client.get(url)
            if r.status_code == 200:
                return r.text
            last = f"HTTP {r.status_code}"
            if r.status_code in (403, 429):   # blocked / rate limited: retrying won't help quickly
                break
        except httpx.HTTPError as e:
            last = str(e)
        time.sleep(1.5 * (attempt + 1))
    raise FetchError(f"{url} -> {last}")
