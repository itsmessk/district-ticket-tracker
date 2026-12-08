"""Detect seat releases for shows that are already on sale.

Theatres often hold back some seats (e.g. a premium tier) and release them later, once the rest
are booked. For every show we remember the LOWEST seat count seen since the last alert, per price
tier and in total, and alert when the count climbs back up from that low point by `threshold`.
Bookings pull the low point down, so a release after a rush is still caught, while a single
cancellation (+1/+2) is ignored.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .models import Show


@dataclass
class Release:
    tiers: list[tuple[str, int, int]] = field(default_factory=list)   # (label, from, to)
    total: tuple[int, int] | None = None                              # (from, to)

    def __bool__(self) -> bool:
        return bool(self.tiers or self.total)

    def text(self, show: Show | None = None) -> str:
        """'PLATINUM 0 -> 12 | total 18 -> 30 seats | other tiers now: GOLD 8, SILVER 10'"""
        parts = [f"{label} {a} -> {b}" for label, a, b in self.tiers]
        out = ", ".join(parts)
        if self.total:
            out += (" | " if out else "") + f"total {self.total[0]} -> {self.total[1]} seats"
        if show is not None:
            changed = {label for label, _, _ in self.tiers}
            rest = [f"{label} {a}" for label, a, _ in show.areas if label not in changed]
            if rest:
                out += " | now: " + ", ".join(rest)
        return out


def snapshot(show: Show) -> dict:
    """Current seat counts: {"total": int|None, "tiers": {label: seats}}."""
    tiers = {label: avail for label, avail, _total in show.areas}
    total = sum(tiers.values()) if tiers else show.seats
    return {"total": total, "tiers": tiers}


def detect(ref: dict | None, show: Show, threshold: int) -> tuple[Release, dict]:
    """Compare `show` with the stored low-water mark. Returns (release found, updated mark)."""
    cur = snapshot(show)
    if not ref:
        return Release(), cur
    low = {"total": cur["total"], "tiers": dict(cur["tiers"])}
    if ref.get("total") is not None and cur["total"] is not None:
        low["total"] = min(ref["total"], cur["total"])
    for label, now in cur["tiers"].items():
        low["tiers"][label] = min(ref.get("tiers", {}).get(label, now), now)

    rel = Release()
    if threshold > 0:
        for label, now in cur["tiers"].items():
            if now - low["tiers"][label] >= threshold:
                rel.tiers.append((label, low["tiers"][label], now))
        if cur["total"] is not None and low["total"] is not None and cur["total"] - low["total"] >= threshold:
            rel.total = (low["total"], cur["total"])
    return rel, (cur if rel else low)
