from __future__ import annotations

import json
import time
from pathlib import Path


class State:
    """Remembers which shows were already announced so you get each alert once."""

    MAX_KEYS = 20000
    SCHEMA = 2     # 2: District language groups are scanned, so newly found shows are recorded silently once

    def __init__(self, path: str):
        self.path = Path(path)
        self.data: dict = {"shows": {}, "failures": {}, "schema": self.SCHEMA}
        if self.path.is_file():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf8"))
                loaded.setdefault("schema", 1)      # files written before schema 2 lack the key
                self.data.update(loaded)
            except (json.JSONDecodeError, OSError):
                pass

    def was_available(self, key: str) -> bool:
        return bool(self.data["shows"].get(key, {}).get("avail"))

    def mark(self, key: str, avail: bool) -> None:
        old = self.data["shows"].get(key, {})
        self.data["shows"][key] = {"avail": avail, "ts": int(time.time())}
        if avail and "seats" in old:
            self.data["shows"][key]["seats"] = old["seats"]

    def seat_ref(self, key: str) -> dict | None:
        return self.data["shows"].get(key, {}).get("seats")

    def set_seat_ref(self, key: str, ref: dict) -> None:
        if key in self.data["shows"]:
            self.data["shows"][key]["seats"] = ref

    def is_known(self, watch_name: str) -> bool:
        """True once a watch has had a successful first look (or has state from before this existed)."""
        prefix = f"{watch_name}#"
        return watch_name in self.data.setdefault("known", []) or any(k.startswith(prefix) for k in self.data["shows"])

    def set_known(self, watch_name: str) -> None:
        if watch_name not in self.data.setdefault("known", []):
            self.data["known"].append(watch_name)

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
