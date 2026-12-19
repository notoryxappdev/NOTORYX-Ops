"""Read-only linked-station standby coverage based on recent successful checks."""
from __future__ import annotations

import math
from typing import Any


def _fresh(value: Any, now: float, max_age: float) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and 0 <= now - value <= max_age)


def standby(stations: list[dict[str, Any]], now: float, max_age: float) -> dict[str, Any]:
    """Simulate losing any one station. No ownership, polling or radio settings change.

    Only recent successful polls from fresh station summaries count as evidence.
    Watch-only stations are not polling standbys. A missing check is unknown.
    """
    targets = {r["key"] for s in stations for r in s["repeaters"] if not r.get("watch_only")}
    coverage: dict[str, set[str]] = {}
    for s in stations:
        fresh = s.get("me") or (_fresh(s.get("received_at"), now, max_age)
                                 and _fresh(s.get("sent_at"), now, max_age))
        coverage[s["id"]] = {
            r["key"] for r in s["repeaters"]
            if fresh and not r.get("watch_only") and r.get("poll_ok") is True
            and _fresh(r.get("checked_at"), now, max_age)
        }
    before = set().union(*coverage.values())
    scenarios = []
    for s in stations:
        sid = s["id"]
        remaining = set().union(*(keys for key, keys in coverage.items() if key != sid))
        lost = before - remaining
        affected = coverage[sid]
        candidates = [
            {"id": candidate["id"], "name": candidate["station"],
             "covered": len(affected & coverage[candidate["id"]])}
            for candidate in stations if candidate["id"] != sid
            and affected & coverage[candidate["id"]]
        ]
        candidates.sort(key=lambda c: (-c["covered"], c["name"].casefold(), c["id"]))
        scenarios.append({"id": sid, "name": s["station"], "me": bool(s.get("me")),
                          "checked_here": len(coverage[sid]), "retained": len(remaining),
                          "lost": len(lost), "candidates": candidates,
                          "lost_keys": sorted(lost)[:50]})
    return {"targets": len(targets), "verified": len(before), "unknown": len(targets - before),
            "max_age_s": max_age, "scenarios": scenarios}
