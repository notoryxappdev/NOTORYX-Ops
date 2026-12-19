"""Evidence-based deterioration in polling success rates."""
from __future__ import annotations

from typing import Any

WINDOW = 24 * 3600
MIN_SAMPLES = 5


def poll_trend(rows: list[dict[str, Any]], now: float) -> dict[str, Any] | None:
    """Compare two non-overlapping 24h windows; never count future samples."""
    prior, recent = [], []
    for r in rows:
        age = now - r["polled_at"]
        if 0 <= age < WINDOW:
            recent.append(bool(r["ok"]))
        elif WINDOW <= age < 2 * WINDOW:
            prior.append(bool(r["ok"]))
    if min(len(prior), len(recent)) < MIN_SAMPLES:
        return None
    baseline, current = sum(prior) / len(prior), sum(recent) / len(recent)
    return {"baseline": baseline, "current": current, "prior_count": len(prior),
            "recent_count": len(recent),
            "degrading": baseline >= 0.8 and sum(not ok for ok in recent) >= 3
            and baseline - current >= 0.25 and current <= 0.7,
            "recovered": current >= 0.8}
