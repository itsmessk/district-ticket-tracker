from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from typing import Any, Iterator

import httpx

from ..models import ProviderResult, Watch


class Provider(ABC):
    name: str

    @abstractmethod
    def fetch(self, client: httpx.Client, watch: Watch) -> ProviderResult:
        """Return every show currently listed for the watch's movie and city.

        Filtering by theatre/date/language is done later by `matching`, so a
        provider only needs to report what the site shows. Raise
        `ticketwatch.http.FetchError` when the site cannot be reached.
        """


def extract_json_after(html: str, marker: re.Pattern[str]) -> Any | None:
    """Parse the JSON value that follows `marker` in the HTML (e.g. `__INITIAL_STATE__ =`)."""
    m = marker.search(html)
    if not m:
        return None
    try:
        value, _ = json.JSONDecoder().raw_decode(html[m.end():])
        return value
    except json.JSONDecodeError:
        return None


def walk(obj: Any) -> Iterator[dict]:
    """Yield every dict nested anywhere inside `obj`."""
    stack = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            yield cur
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)
