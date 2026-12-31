from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .models import Watch


@dataclass
class Settings:
    interval_seconds: int = 300
    jitter_seconds: int = 30
    state_file: str = "state.json"
    alert_after_failures: int = 3
    heartbeat_hours: float = 24    # "still watching" message every N hours, so silence never hides a dead bot; 0 = off


@dataclass
class Config:
    settings: Settings = field(default_factory=Settings)
    notifiers: list[dict] = field(default_factory=lambda: [{"type": "console"}])
    watches: list[Watch] = field(default_factory=list)


def load_dotenv(path: str = ".env") -> None:
    """Minimal .env reader so the tool has no extra dependency. Real env vars win."""
    p = Path(path)
    if not p.is_file():
        return
    for line in p.read_text(encoding="utf8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _as_list(v) -> list[str]:
    if v is None:
        return []
    return [str(x) for x in v] if isinstance(v, list) else [str(v)]


def parse_times(v) -> str:
    """Validate a showtime window such as "18:00-23:30" (24h clock). Empty/None = any time."""
    from .matching import parse_window
    v = "" if v is None else str(v).strip()
    if v and parse_window(v) is None:
        raise ValueError(f"times must look like 18:00-23:30 (24h), got '{v}'")
    return v


def parse_watch(raw: dict) -> Watch:
    for req in ("movie", "city"):
        if not raw.get(req):
            raise ValueError(f"Each watch needs '{req}'. Got: {raw}")
    w = Watch(
        name=str(raw.get("name") or f"{raw['movie']} ({raw['city']})"),
        movie=str(raw["movie"]), city=str(raw["city"]),
        theatres=_as_list(raw.get("theatres")), dates=_as_list(raw.get("dates")),
        languages=_as_list(raw.get("languages")), formats=_as_list(raw.get("formats")),
        min_seats=int(raw.get("min_seats", 1)), urls=dict(raw.get("urls") or {}),
        max_dates=int(raw.get("max_dates", 7)), times=parse_times(raw.get("times")), seat_alert=int(raw.get("seat_alert", 5)),
    )
    if raw.get("providers"):
        w.providers = [p.lower() for p in _as_list(raw["providers"])]
    return w


def load_config(path: str) -> Config:
    data = yaml.safe_load(Path(path).read_text(encoding="utf8")) or {}
    cfg = Config()
    s = data.get("settings") or {}
    cfg.settings = Settings(**{k: s[k] for k in s if k in Settings.__dataclass_fields__})
    if data.get("notifiers"):
        cfg.notifiers = data["notifiers"]
    cfg.watches = [parse_watch(w) for w in data.get("watches") or []]
    if not cfg.watches:
        raise ValueError(f"{path} defines no watches")
    return cfg
