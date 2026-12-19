"""Network-wide packets from a CoreScope server.

CoreScope (https://github.com/Kpa-clawbot/CoreScope) collects packets from many observers
and serves them over a public web API. Many regions run one, so a station with no MQTT
broker of its own still sees what the whole mesh hears.

Ops only reads from CoreScope. Nothing from the station radio is ever sent to it.

Three things happen per server:

* the live feed (``/ws``) sends every observation as it arrives. Each one carries the raw
  packet and the path that observer heard it on, so it goes through the same decoder and
  store as MQTT and radio packets.
* on every (re)connect the packets missed while the station was down are fetched from
  ``/api/packets`` (up to ``BACKFILL_MAX_S``), so the map and feed have no hole in them.
* every few hours the server's node list seeds nodes the station hasn't heard an advert
  from yet, so a new station shows the whole network on its first minute, not after a day
  of adverts.

An observation already stored (same packet, same observer, same path; for example from an
MQTT broker that CoreScope also reads) is skipped, so the counts don't double.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any

from . import __version__, godark
from .config import CoreScopeSource
from .ingest import Ingest
from .net import tls_context, urlopen

log = logging.getLogger(__name__)

USER_AGENT = f"NOTORYX-Ops/{__version__} (CoreScope reader)"
BACKFILL_MAX_S = 30 * 60          # never fetch more than half an hour of missed packets
BACKFILL_LIMIT = 1000             # transmissions per backfill request
SEED_EVERY_S = 6 * 3600           # node list refresh
SEED_PAGE = 500
SEED_MAX_PAGES = 40               # 20,000 nodes is more than any regional server has
TRACE = 0x09
ROLES = {"repeater": "repeater", "companion": "companion", "chat": "companion", "room": "room",
         "room_server": "room", "sensor": "sensor"}

# Well-known public servers, offered in the settings page. Any CoreScope address works.
KNOWN_SERVERS = [
    ("https://corescope.chicagolandmesh.org", "Chicagoland Mesh (Chicago, IL)"),
    ("https://analyzer.cascadiamesh.org", "CascadiaMesh (Pacific Northwest)"),
    ("https://analyzer.mc.flmesh.us", "Florida Mesh (Florida)"),
    ("https://corescope.timmins.net", "Michigan (Detroit, Grand Rapids, Flint)"),
    ("https://corescope.mspmesh.org", "MSP Mesh (Minneapolis-St. Paul, MN)"),
    ("https://analyzer.nashme.sh", "NashMesh (Nashville, TN)"),
    ("https://analyzer.meshcore.cz", "MeshCore CZ (Czech Republic)"),
    ("https://corescope.mayomesh.net", "Mayo Mesh (Ireland, Scotland, Isle of Man)"),
    ("https://corescope.meshrheinland.de", "Mesh Rheinland (Germany)"),
]


def normalize_url(url: str) -> str:
    """Reduce whatever was pasted ("analyzer.x.org/live#/live", "https://x.org/") to the server's base address."""
    u = (url or "").strip()
    if not u:
        raise ValueError("Enter the CoreScope server's address.")
    if "://" not in u:
        u = "https://" + u
    p = urllib.parse.urlsplit(u)
    if p.scheme not in ("http", "https") or not p.netloc:
        raise ValueError("The CoreScope address must look like https://corescope.example.org")
    path = p.path.rstrip("/")
    for page in ("/live", "/packets", "/nodes", "/map", "/channels", "/observers", "/ws", "/api"):
        if path.endswith(page):
            path = path[: -len(page)]
    return f"{p.scheme}://{p.netloc}{path.rstrip('/')}"


def ws_url(base: str) -> str:
    return ("wss://" + base[8:] if base.startswith("https://") else "ws://" + base[7:]) + "/ws"


def _num(v: Any) -> float | None:
    try:
        return None if v in (None, "", "None") else float(v)
    except (TypeError, ValueError):
        return None


def _ts(v: Any) -> float | None:
    """CoreScope's ISO times ("2026-12-17T21:46:19.000Z") as epoch seconds."""
    if not isinstance(v, str) or not v:
        return None
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _path(v: Any) -> list[str] | None:
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except json.JSONDecodeError:
            return None
    if not isinstance(v, list) or not all(isinstance(h, str) for h in v):
        return None
    return [h.lower() for h in v]


def with_path(raw: bytes, path: list[str] | None) -> bytes:
    """The packet as this observer heard it: CoreScope keeps one raw copy per transmission
    and the path of each observation separately, so the observer's path is put back in.

    Trace packets are left alone: their header path is signal readings, not hops.
    """
    if path is None or len(raw) < 2 or (raw[0] >> 2) & 0x0F == TRACE:
        return raw
    try:
        hops = [bytes.fromhex(h) for h in path]
    except ValueError:
        return raw
    size = len(hops[0]) if hops else None
    if hops and (size not in (1, 2, 3) or any(len(h) != size for h in hops) or len(hops) > 63):
        return raw
    i = 1 + (4 if raw[0] & 0x03 in (0, 3) else 0)
    if len(raw) <= i:
        return raw
    old = raw[i]
    old_size = (old >> 6) + 1
    end = i + 1 + (old & 0x3F) * old_size
    if end > len(raw):
        return raw
    if size is None:
        size = old_size if old_size != 4 else 1
    return raw[:i] + bytes([len(hops) | ((size - 1) << 6)]) + b"".join(hops) + raw[end:]


def parse_observation(o: dict[str, Any], raw_hex: str | None = None) -> dict[str, Any] | None:
    """One observation (a live feed packet, or one entry of a packet's observations) as ingest arguments."""
    if str(o.get("direction") or "rx").lower() != "rx":
        return None  # an observer's own transmissions aren't reception data
    raw_hex = o.get("raw_hex") or raw_hex
    if not isinstance(raw_hex, str) or not raw_hex:
        return None
    try:
        raw = bytes.fromhex(raw_hex)
    except ValueError:
        return None
    key = o.get("observer_id")
    key = key.lower() if isinstance(key, str) and key else None
    name = o.get("observer_name") or (key[:8] if key else "CoreScope")
    path = _path(o.get("path_json"))
    return {
        "raw": with_path(raw, path),
        "observer": str(name),
        "observer_key": key,
        "snr": _num(o.get("snr")),
        "rssi": _num(o.get("rssi")),
        "at": _ts(o.get("observed_at") or o.get("timestamp")),
    }


class CoreScopeFeed:
    def __init__(self, source: CoreScopeSource, ingest: Ingest, fetch=None, connect=None):
        self.source = source
        self.ingest = ingest
        self.store = ingest.store
        self.base = normalize_url(source.url)
        self.state = "connecting"
        self.error: str | None = None
        self.messages = 0
        self.skipped = 0
        self.backfilled = 0
        self.nodes_seeded = 0
        self.connected_at: float | None = None
        self.down_since: float | None = None     # when the server was last lost or refused us
        self.last_packet_at: float | None = None
        self._fetch = fetch or self._http_get
        self._connect = connect
        self._task: asyncio.Task | None = None
        self._seed_task: asyncio.Task | None = None
        self._names: dict[str, str] = {}

    @property
    def tag(self) -> str:
        return f"corescope:{self.source.name}"

    def info(self) -> dict[str, Any]:
        return {"name": self.source.name, "url": self.base, "state": self.state, "error": self.error,
                "messages": self.messages, "duplicates": self.skipped, "backfilled": self.backfilled,
                "nodes_seeded": self.nodes_seeded, "connected_at": self.connected_at,
                "down_since": self.down_since, "last_packet_at": self.last_packet_at}

    # ---- lifecycle -------------------------------------------------------
    def start(self, loop: asyncio.AbstractEventLoop | None = None) -> None:
        loop = loop or asyncio.get_running_loop()
        self._task = loop.create_task(self._run(), name=f"corescope-{self.source.name}")
        if self.source.seed_nodes:
            self._seed_task = loop.create_task(self._seed_loop(), name=f"corescope-seed-{self.source.name}")

    def stop(self) -> None:
        for t in (self._task, self._seed_task):
            if t:
                t.cancel()
        self.state = "stopped"

    # ---- HTTP ------------------------------------------------------------
    def _http_get(self, path: str, timeout: float = 30) -> Any:
        req = urllib.request.Request(self.base + path, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        with urlopen(req, timeout=timeout) as r:
            return json.load(r)

    async def _get(self, path: str, timeout: float = 30) -> Any:
        return await asyncio.to_thread(self._fetch, path, timeout)

    # ---- packets ---------------------------------------------------------
    def _observer_name(self, key: str | None, name: str) -> str:
        """Use the name the station already knows this observer by (from MQTT), so its counts stay in one row."""
        if not key:
            return name
        if key not in self._names:
            r = self.store.one("SELECT name FROM observers WHERE public_key = ? ORDER BY last_seen DESC LIMIT 1", (key,))
            self._names[key] = r["name"] if r else name
        return self._names[key]

    def handle(self, obs: dict[str, Any], backfill: bool = False) -> bool:
        """Store one parsed observation. False when it was already stored or couldn't be decoded."""
        now = time.time()
        at = obs.get("at")
        if at is None or (not backfill and abs(at - now) > 300) or at > now + 60:
            at = now  # live: trust our own clock unless theirs is close
        name = self._observer_name(obs.get("observer_key"), obs["observer"])
        ev = self.ingest.handle(obs["raw"], name, self.tag, obs.get("snr"), obs.get("rssi"), received_at=at,
                                observer_key=obs.get("observer_key"), dedupe=True, live=not backfill)
        if ev is None:
            self.skipped += 1
            return False
        return True

    def on_message(self, text: str | bytes) -> None:
        try:
            msg = json.loads(text)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return
        if not isinstance(msg, dict) or msg.get("type") != "packet" or not isinstance(msg.get("data"), dict):
            return
        obs = parse_observation(msg["data"])
        if obs is None:
            return
        self.messages += 1
        self.last_packet_at = time.time()
        self.handle(obs)

    async def backfill(self) -> int:
        """Fetch the observations missed since this source last delivered one (at most half an hour)."""
        now = time.time()
        r = self.store.one("SELECT MAX(received_at) AS t FROM packets WHERE source = ?", (self.tag,))
        since = max((r or {}).get("t") or 0, now - BACKFILL_MAX_S)
        iso = datetime.fromtimestamp(since, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        data = await self._get(f"/api/packets?limit={BACKFILL_LIMIT}&since={iso}&expand=observations", 45)
        packets = data.get("packets", []) if isinstance(data, dict) else []
        items = []
        for p in packets:
            for o in p.get("observations") or [p]:
                obs = parse_observation(o, p.get("raw_hex"))
                if obs and (obs["at"] or 0) >= since - 1:
                    items.append(obs)
        items.sort(key=lambda o: o["at"] or 0)
        n = 0
        for i, obs in enumerate(items):
            if self.handle(obs, backfill=True):
                n += 1
            if i % 200 == 199:
                await asyncio.sleep(0)  # let the dashboard breathe during a big catch-up
        self.backfilled += n
        if n:
            log.info("CoreScope %s: caught up on %d missed observations", self.source.name, n)
        return n

    async def _run(self) -> None:
        import websockets

        delay = 2.0
        while True:
            if godark.is_dark():  # the station stops this feed when it goes dark; never reconnect meanwhile
                self.state, self.error = "stopped", godark.TX_MESSAGE
                return
            self.state = "connecting"
            try:
                connect = self._connect or (lambda: websockets.connect(
                    ws_url(self.base), ssl=tls_context() if self.base.startswith("https") else None,
                    user_agent_header=USER_AGENT, open_timeout=20, ping_interval=30, ping_timeout=30,
                    max_size=4 * 1024 * 1024))
                async with connect() as ws:
                    self.state, self.error, self.connected_at = "connected", None, time.time()
                    self.down_since = None
                    delay = 2.0
                    try:
                        await self.backfill()
                    except Exception as exc:  # noqa: BLE001 - missing history must never stop the live feed
                        log.warning("CoreScope %s: catch-up failed: %s", self.source.name, exc)
                    async for text in ws:
                        self.on_message(text)
                self.state = "disconnected"
                self.down_since = self.down_since or time.time()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                self.state, self.error = "error", str(exc) or exc.__class__.__name__
                self.down_since = self.down_since or time.time()
                log.info("CoreScope %s: %s; retrying in %.0f s", self.source.name, self.error, delay)
            await asyncio.sleep(delay + random.uniform(0, 1))
            delay = min(delay * 2, 120)

    # ---- nodes -----------------------------------------------------------
    def _seed_key(self) -> str:
        return f"corescope_seed:{self.base}"

    async def seed_nodes(self) -> int:
        """Add the server's node list. Nodes the station already knows keep their own data."""
        now = time.time()
        added = 0
        for page in range(SEED_MAX_PAGES):
            data = await self._get(f"/api/nodes?limit={SEED_PAGE}&offset={page * SEED_PAGE}", 45)
            nodes = data.get("nodes", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
            for n in nodes:
                key = (n.get("public_key") or "").lower()
                if len(key) != 64:
                    continue
                seen = min(_ts(n.get("last_seen")) or _ts(n.get("last_heard")) or now, now)
                lat, lon = _num(n.get("lat")), _num(n.get("lon"))
                if not lat and not lon:
                    lat = lon = None  # CoreScope lists "no position" as 0, 0
                if self.store.seed_node(key, n.get("name") or None, ROLES.get(str(n.get("role") or "").lower(), "unknown"),
                                        lat, lon, seen):
                    added += 1
            await asyncio.sleep(0)
            if not nodes or len(nodes) < SEED_PAGE or (isinstance(data, dict) and data.get("has_more") is False):
                break
        self.store.set_meta(self._seed_key(), str(now))
        self.nodes_seeded += added
        log.info("CoreScope %s: node list read, %d new nodes", self.source.name, added)
        return added

    async def _seed_loop(self) -> None:
        while True:
            last = float(self.store.get_meta(self._seed_key()) or 0)
            wait = last + SEED_EVERY_S - time.time()
            if wait > 0:
                await asyncio.sleep(min(wait, SEED_EVERY_S))
                continue
            try:
                await self.seed_nodes()
                await asyncio.sleep(SEED_EVERY_S)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.warning("CoreScope %s: node list failed: %s", self.source.name, exc)
                await asyncio.sleep(300)
