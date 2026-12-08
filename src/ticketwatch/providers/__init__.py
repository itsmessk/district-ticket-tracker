from __future__ import annotations

from .base import Provider
from .bookmyshow import BookMyShow
from .district import District

PROVIDERS: dict[str, type[Provider]] = {
    "bookmyshow": BookMyShow,
    "district": District,
}


def get_provider(name: str) -> Provider:
    try:
        return PROVIDERS[name.lower()]()
    except KeyError:
        raise ValueError(f"Unknown provider '{name}'. Available: {', '.join(PROVIDERS)}") from None
