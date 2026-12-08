from __future__ import annotations

import json
import time
from pathlib import Path


class State:
    """Remembers which shows were already announced so you get each alert once."""

    MAX_KEYS = 5000

    def __init__(self, path: str):
        self.path = Path(path)
        self.data: dict = {"shows": {}, "failures": {}}
        if self.path.is_file():
            try:
                self.data.update(json.loads(self.path.read_text(encoding="utf8")))
            except (json.JSONDecodeError, OSError):
                pass

    def was_available(self, key: str) -> bool:
        return bool(self.data["shows"].get(key, {}).get("avail"))

    def mark(self, key: str, avail: bool) -> None:
        self.data["shows"][key] = {"avail": avail, "ts": int(time.time())}

    def failures(self, key: str) -> int:
        return int(self.data["failures"].get(key, 0))

    def set_failures(self, key: str, n: int) -> None:
        self.data["failures"][key] = n

    def save(self) -> None:
        shows = self.data["shows"]
        if len(shows) > self.MAX_KEYS:
            keep = sorted(shows.items(), key=lambda kv: kv[1]["ts"])[-self.MAX_KEYS:]
            self.data["shows"] = dict(keep)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1), encoding="utf8")
        tmp.replace(self.path)
