from __future__ import annotations

import copy
import json
import threading
from dataclasses import asdict, fields
from pathlib import Path

from .models import Watch


class RuntimeStore:
    """Watches and switches that can be changed while running (from the Telegram bot).

    config.yaml only *seeds* this on the first start. After that the saved file wins, so
    edits made in Telegram survive restarts and redeploys. Delete the file to re-seed.
    """

    def __init__(self, path: str, seed: list[Watch]):
        self.path = Path(path)
        self.lock = threading.RLock()
        self.watches: list[Watch] = []
        self.paused = False
        self.interval: int | None = None      # None = use config.yaml
        if not self._load():
            self.watches = copy.deepcopy(seed)
            self.save()

    def _load(self) -> bool:
        if not self.path.is_file():
            return False
        try:
            raw = json.loads(self.path.read_text(encoding="utf8"))
            known = {f.name for f in fields(Watch)}
            self.watches = [Watch(**{k: v for k, v in w.items() if k in known}) for w in raw["watches"]]
            self.paused = bool(raw.get("paused", False))
            self.interval = raw.get("interval")
            return True
        except (json.JSONDecodeError, KeyError, TypeError, OSError):
            return False

    def save(self) -> None:
        with self.lock:
            data = {"watches": [asdict(w) for w in self.watches], "paused": self.paused,
                    "interval": self.interval}
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=1), encoding="utf8")
            tmp.replace(self.path)

    def snapshot(self) -> tuple[list[Watch], bool, int | None]:
        with self.lock:
            return copy.deepcopy(self.watches), self.paused, self.interval
