"""Reads the check-in and SOS messages the NOTORYX phone apps send as plain text.

The apps send these as ordinary text, so any radio app can read them. The forms are:

    [NOTORYX SOS] Need help | 2026-05-02 14:05 UTC | Pos 44.26012,-72.57501 | Battery 62%
    [NOTORYX SOS] Need help | 2026-05-02 14:05 UTC | Radio advert 44.2601,-72.5750 (may be stale)
    [NOTORYX SOS] Need help | 2026-05-02 14:05 UTC | No position
    [NOTORYX SOS] All clear | 2026-05-02 14:40 UTC
    [NOTORYX Check-in] I'm OK | 2026-05-02 13:00 UTC | Pos 44.26012,-72.57501 | Battery 80%
    CHECK-IN: I'm safe. Back by six [fs:1a2b]

"Radio advert ... (may be stale)" is the position the sender's radio last advertised, which can
be old. "Pos" is the phone's own reading. The last form is the text copy of an open check-in:
one of four fixed statuses, an optional note, and a four digit id shared with its data packet.

Releases from before the apps were renamed used "[Bastion SOS]" and "[Bastion Check-in]";
both are still read.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

SOS_TAGS = ("[NOTORYX SOS]", "[Bastion SOS]")
CHECKIN_TAGS = ("[NOTORYX Check-in]", "[Bastion Check-in]")

# Status keys the status board uses, with the words shown for each.
STATUS_LABELS = {
    "ok": "I'm OK",
    "camp": "At camp",
    "delayed": "Delayed",
    "returning": "Heading back",
    "moving": "On my way",
    "arrived": "At the meeting point",
    "help": "Need help",
    "sos": "SOS",
    "clear": "All clear",
    "other": "Checked in",
}
# Statuses that mean someone needs help now.
URGENT = ("sos", "help")

_CHECKIN_WORDS = {"i'm ok": "ok", "at camp": "camp", "delayed": "delayed", "heading back": "returning"}
_OPEN_WORDS = (("I'm safe", "ok"), ("Need help", "help"), ("On my way", "moving"), ("At the meeting point", "arrived"))

_STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}) UTC$")
_POS = re.compile(r"^(Radio advert|Pos)\s+(-?\d{1,2}\.\d+),\s*(-?\d{1,3}\.\d+)(\s*\(may be stale\))?$")
_BATTERY = re.compile(r"^Battery (\d{1,3})%$")
_TWIN_TAG = re.compile(r"\s*\[fs:([0-9a-f]{4})\]\s*$")
_TWIN_POS = re.compile(r"\s*\|\s*(-?\d{1,2}\.\d+),(-?\d{1,3}\.\d+)$")
MAX_NOTE = 80


def _pos_ok(lat: float, lon: float) -> bool:
    return -90 <= lat <= 90 and -180 <= lon <= 180 and (abs(lat) > 0.000001 or abs(lon) > 0.000001)


def _tagged(text: str, tags: tuple[str, ...]) -> str | None:
    for tag in tags:
        if text.startswith(tag):
            return text[len(tag):]
    return None


def _blank(kind: str, status: str, label: str) -> dict[str, Any]:
    return {"kind": kind, "status": status, "label": label, "note": "", "stamp": None, "sent_at": None,
            "lat": None, "lon": None, "position_stale": False, "no_position": False, "battery": None, "twin_id": None}


def _fields(out: dict[str, Any], parts: list[str]) -> None:
    """Read the " | " separated fields after the status words. Unknown fields are skipped."""
    for part in parts:
        m = _STAMP.match(part)
        if m:
            out["stamp"] = m.group(1)
            try:
                out["sent_at"] = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc).timestamp()
            except ValueError:
                pass
            continue
        m = _POS.match(part)
        if m:
            lat, lon = float(m.group(2)), float(m.group(3))
            if _pos_ok(lat, lon):
                out["lat"], out["lon"] = lat, lon
                out["position_stale"] = m.group(1) == "Radio advert"
            continue
        m = _BATTERY.match(part)
        if m and 0 <= int(m.group(1)) <= 100:
            out["battery"] = int(m.group(1))
            continue
        if part == "No position":
            out["no_position"] = True


def parse(text: str | None) -> dict[str, Any] | None:
    """A check-in, SOS or all clear from a phone app, or None for any other text.

    Returns kind ("sos", "all_clear" or "checkin"), status (a key of STATUS_LABELS), label (the
    sender's own words), note, stamp and sent_at (the sender's clock), lat, lon, position_stale,
    no_position, battery and twin_id.
    """
    t = (text or "").strip()
    rest = _tagged(t, SOS_TAGS)
    if rest is not None:
        parts = [p.strip() for p in rest.split("|")]
        head = " ".join(parts[0].split())
        if head.lower() == "all clear":
            out = _blank("all_clear", "clear", "All clear")
        else:
            # Anything else under the SOS tag counts as an SOS: missing one is the worse mistake.
            out = _blank("sos", "sos", head[:40] or "Need help")
        _fields(out, parts[1:])
        return out
    rest = _tagged(t, CHECKIN_TAGS)
    if rest is not None:
        parts = [p.strip() for p in rest.split("|")]
        head = " ".join(parts[0].split())
        status = _CHECKIN_WORDS.get(head.lower().replace("’", "'"), "other")
        out = _blank("checkin", status, head[:40] or STATUS_LABELS["other"])
        _fields(out, parts[1:])
        return out
    return _parse_open(t)


def _parse_open(t: str) -> dict[str, Any] | None:
    """The text copy of an open check-in: "CHECK-IN: <status>. <note> [fs:<id>]"."""
    if not t.startswith("CHECK-IN: "):
        return None
    tag = _TWIN_TAG.search(t)
    if not tag or int(tag.group(1), 16) == 0:
        return None
    body = t[len("CHECK-IN: "):tag.start()]
    lat = lon = None
    pos = _TWIN_POS.search(body)
    if pos and _pos_ok(float(pos.group(1)), float(pos.group(2))):
        lat, lon = float(pos.group(1)), float(pos.group(2))
        body = body[:pos.start()]
    for words, status in _OPEN_WORDS:
        if body.startswith(words + "."):
            out = _blank("checkin", status, words)
            out["note"] = " ".join(body[len(words) + 1:].split())[:MAX_NOTE]
            out["lat"], out["lon"] = lat, lon
            out["twin_id"] = tag.group(1)
            return out
    return None
