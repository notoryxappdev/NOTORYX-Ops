"""Source down or just quiet: why the map or the packet feed is empty.

An empty feed means one of two very different things. Either a source can't be reached (the
station radio is unplugged, an MQTT broker or CoreScope server is down, an observer stopped
reporting), or everything is connected and nobody on the mesh is talking. This module tells
the two apart for every source and every observer, and says when each was last healthy.

It only reads state the feeds already keep; nothing here touches the network.
"""

from __future__ import annotations

import time
from collections import Counter
from typing import Any

QUIET_AFTER_S = 15 * 60
"""A connected source with nothing heard for this long is "quiet"."""
OBSERVER_SILENT_AFTER_S = 30 * 60
"""An observer with no packet (or sign of life) for this long is no longer "live"."""

# One status per source, worst first.
DOWN, CONNECTING, DARK, QUIET, LIVE, OFF = "down", "connecting", "dark", "quiet", "live", "off"
# One status per observer.
OBS_LIVE = "live"            # heard from recently
OBS_QUIET = "quiet"          # its feed is up, the observer is alive, but nothing has been heard
OBS_SILENT = "silent"        # its feed is up and others on it report, but this one stopped
OBS_SOURCE_DOWN = "source_down"  # the radio, broker or server it comes through can't be reached
OBS_DARK = "dark"            # its feed is cut because the station is dark
OBS_UNKNOWN = "unknown"      # its feed is no longer set up, so only the last packet is known


def source_status(
    kind: str,
    sid: str,
    name: str,
    state: str,
    *,
    now: float,
    error: str | None = None,
    up_since: float | None = None,
    down_since: float | None = None,
    last_packet: float | None = None,
    dark: bool = False,
    receives_while_dark: bool = False,
) -> dict[str, Any]:
    """The status of one source (station radio, MQTT broker or CoreScope server).

    state is the feed's own connection state: connected, connecting, disconnected, error,
    stopped or off. last_healthy is when the source was last known to be connected: now when
    it is up, the moment it dropped when it is down, None when it never connected.
    """
    up = state == "connected"
    if state == "off":
        status = OFF
    elif dark and not receives_while_dark and not up:
        status = DARK
    elif up:
        last_sign = max(last_packet or 0.0, up_since or 0.0)
        status = QUIET if now - last_sign > QUIET_AFTER_S else LIVE
    elif state == "connecting" and up_since is None and not error:
        status = CONNECTING  # the first try since start-up: not down yet
    else:
        status = DOWN
    if up:
        last_healthy: float | None = now
    elif up_since is not None:
        # It was up once: healthy until the moment it dropped (or, failing that, when it last came up).
        last_healthy = down_since if down_since is not None and down_since >= up_since else up_since
    else:
        last_healthy = None  # never connected since the station started
    return {
        "id": sid,
        "kind": kind,
        "name": name,
        "state": state,
        "status": status,
        "error": error if status in (DOWN, CONNECTING) else None,
        "up_since": up_since if up else None,
        "down_since": down_since if status == DOWN else None,
        "last_packet": last_packet,
        "last_healthy": last_healthy,
    }


def observer_status(row: dict[str, Any], feed: dict[str, Any] | None, *, now: float,
                    others_reporting: bool = False, alive_at: float | None = None,
                    offline_at: float | None = None) -> dict[str, Any]:
    """The status of one observer, given the feed (source) its packets come through.

    others_reporting: another observer on the same feed sent a packet recently, so the feed
    itself is carrying traffic. alive_at: the last sign of life from the observer that wasn't
    a packet (an MQTT status message, say). offline_at: when it said it went offline.
    """
    last_seen = row.get("last_seen")
    heard = max(last_seen or 0.0, alive_at or 0.0)
    recent_packet = last_seen is not None and now - last_seen < OBSERVER_SILENT_AFTER_S
    alive = alive_at is not None and now - alive_at < OBSERVER_SILENT_AFTER_S and not (
        offline_at is not None and offline_at >= alive_at)
    if feed is None:
        status = OBS_LIVE if recent_packet else OBS_UNKNOWN
    elif feed["status"] == DARK:
        status = OBS_DARK
    elif feed["status"] in (DOWN, CONNECTING, OFF):
        status = OBS_SOURCE_DOWN
    elif recent_packet:
        status = OBS_LIVE
    elif alive:
        status = OBS_QUIET
    elif offline_at is not None and (last_seen is None or offline_at >= last_seen):
        status = OBS_SILENT
    elif others_reporting:
        status = OBS_SILENT
    else:
        status = OBS_QUIET  # the whole feed is quiet: nothing points at this observer in particular
    if status == OBS_SOURCE_DOWN:
        # It can't have been healthy after the feed it comes through went down.
        fl = feed.get("last_healthy") if feed else None
        last_healthy = min(heard, fl) if heard and fl else (fl or heard or None)
    else:
        last_healthy = heard or None
    return {
        "status": status,
        "feed": feed["id"] if feed else None,
        "feed_name": feed["name"] if feed else None,
        "feed_status": feed["status"] if feed else None,
        "last_healthy": last_healthy,
        "alive_at": alive_at,
        "offline_at": offline_at,
    }


def feed_for(source_tag: str | None, feeds: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """The feed an observer's packets came through, from the source tag stored with them."""
    if not source_tag:
        return None
    if source_tag == "demo":
        return feeds.get("radio")
    return feeds.get(source_tag)


def summary(sources: list[dict[str, Any]], *, now: float, dark: bool = False) -> dict[str, Any]:
    """One line for the whole station: is an empty feed a broken source or a quiet mesh?"""
    active = [s for s in sources if s["status"] != OFF]
    down = [s for s in active if s["status"] == DOWN]
    reachable = [s for s in active if s["status"] in (LIVE, QUIET)]
    cut = [s for s in active if s["status"] == DARK]
    connecting = [s for s in active if s["status"] == CONNECTING]
    last_packet = max((s["last_packet"] or 0.0 for s in active), default=0.0) or None
    names = ", ".join(s["name"] for s in down)
    if not active:
        state = "none"
        text = ("No packet sources are set up, so nothing can be heard. Connect the station radio or add an MQTT broker "
                "or CoreScope server in Settings.")
    elif not reachable and down:
        state = "all_down"
        text = (f"No packet source can be reached ({names}). An empty feed here means the station can't hear the mesh, "
                "not that the mesh is quiet.")
    elif not reachable and connecting:
        state = "connecting"
        text = "Connecting to the packet sources…"
    elif not reachable and cut:
        state = "dark"
        text = "The station is dark, so its MQTT and CoreScope feeds are cut until Go live."
    elif down:
        state = "some_down"
        text = f"Can't reach {names}. Packets from the other sources still come in."
    elif reachable and all(s["status"] == QUIET for s in reachable):
        state = "quiet"
        text = "Every source is connected but nothing has been heard lately: the mesh is quiet, not the station broken."
    elif connecting:
        state = "ok"
        text = f"Packets are coming in. Still connecting to {', '.join(s['name'] for s in connecting)}."
    else:
        state = "ok"
        text = "Every source is connected."
    return {"state": state, "text": text, "down": len(down), "reachable": len(reachable), "dark": dark,
            "last_packet": last_packet}


# ---- reading the running station -------------------------------------------------------------


def _last_packets(store) -> dict[str, float]:
    return {r["source"]: r["t"] for r in store.q("SELECT source, MAX(last_seen) t FROM observers GROUP BY source")}


def collect(station, now: float | None = None) -> dict[str, Any]:
    """Status of every source and observer of a running station."""
    now = now or time.time()
    dark = station.dark.active
    last = _last_packets(station.store)
    radio = station.radio
    ri = radio.info()
    radio_tag = "radio"
    radio_last = last.get(radio_tag)
    if station.demo:
        radio_last = max(radio_last or 0.0, last.get("demo") or 0.0) or None
    sources = [source_status(
        "radio", radio_tag, ri.get("name") or "Station radio", ri.get("state") or "off", now=now,
        error=ri.get("error"), up_since=ri.get("connected_at"), down_since=getattr(radio, "disconnected_since", None),
        last_packet=radio_last, dark=dark, receives_while_dark=True)]
    for m in station.mqtt:
        tag = f"mqtt:{m.source.name}"
        sources.append(source_status(
            "mqtt", tag, m.source.name, m.state, now=now,
            error=m.error, up_since=m.connected_at, down_since=m.down_since,
            last_packet=max(m.last_packet_at or 0.0, last.get(tag) or 0.0) or None, dark=dark))
    for c in station.corescope:
        tag = c.tag
        sources.append(source_status(
            "corescope", tag, c.source.name, c.state, now=now, error=c.error, up_since=c.connected_at,
            down_since=c.down_since, last_packet=max(c.last_packet_at or 0.0, last.get(tag) or 0.0) or None, dark=dark))
    feeds = {s["id"]: s for s in sources}
    alive: dict[str, tuple[float | None, float | None]] = {}
    for m in station.mqtt:
        for key, (seen, off) in m.observer_signs().items():
            alive[key] = (seen, off)
    rows = station.store.q("SELECT name, source, public_key, last_seen FROM observers ORDER BY last_seen DESC")
    reporting = Counter(r["source"] for r in rows if now - r["last_seen"] < OBSERVER_SILENT_AFTER_S)
    observers = []
    for r in rows:
        row = dict(r)
        feed = feed_for(row["source"], feeds)
        mine = 1 if now - row["last_seen"] < OBSERVER_SILENT_AFTER_S else 0
        others = reporting[row["source"]] - mine > 0
        seen, off = alive.get((row.get("public_key") or "").lower(), (None, None))
        observers.append({"name": row["name"], "source": row["source"], "last_seen": row["last_seen"],
                          **observer_status(row, feed, now=now, others_reporting=others, alive_at=seen, offline_at=off)})
    return {"now": now, "sources": sources, "observers": observers, "summary": summary(sources, now=now, dark=dark),
            "quiet_after_s": QUIET_AFTER_S, "observer_silent_after_s": OBSERVER_SILENT_AFTER_S}
