"""Observer packets from MQTT brokers.

Observers are radios that log every packet they hear and publish it to a broker. Topics
usually look like meshcore/<region>/<observer key>/packets with a JSON body that carries
the raw packet as hex. Plain hex bodies work too.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from .config import MqttSource
from .ingest import Ingest

log = logging.getLogger(__name__)

RAW_FIELDS = ("raw", "hex", "payload", "data", "packet")
MAX_OBSERVER_SIGNS = 2000  # observers whose last sign of life is remembered, per broker


def _num(v: Any) -> float | None:
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


def observer_sign(topic: str, body: bytes) -> tuple[str, bool] | None:
    """(observer key, online) for any message on an observer's topic, packets and status messages alike.

    Observers usually publish to meshcore/<region>/<observer key>/<kind>. A status message saying
    "offline" (often the broker's last will when an observer drops off) counts as offline; anything
    else from the observer shows it is alive, even when it has no packet to pass on."""
    parts = topic.split("/")
    if len(parts) < 4 or len(parts[2]) < 8:
        return None
    key = parts[2].lower()
    if parts[-1].lower() != "status":
        return key, True
    text = body[:512].decode("utf-8", "replace").strip().lower()
    status = text
    if text.startswith("{"):
        try:
            msg = json.loads(text)
        except json.JSONDecodeError:
            msg = {}
        status = str(msg.get("status") or msg.get("state") or "") if isinstance(msg, dict) else ""
    return key, status.strip().strip('"') not in ("offline", "disconnected", "down")


def parse_message(topic: str, body: bytes) -> dict[str, Any] | None:
    """Pull the raw packet, signal and observer out of one MQTT message."""
    parts = topic.split("/")
    observer_key = parts[2] if len(parts) >= 4 and len(parts[2]) >= 8 else None
    text = body.decode("utf-8", "replace").strip()
    if not text:
        return None
    if text[0] != "{":
        try:
            bytes.fromhex(text)
        except ValueError:
            return None
        return {"raw": text, "observer": observer_key or topic, "observer_key": observer_key}
    try:
        msg = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(msg, dict):
        return None
    if str(msg.get("direction", "rx")).lower() == "tx":
        return None  # the observer's own transmissions are not reception data
    raw = next((msg[f] for f in RAW_FIELDS if isinstance(msg.get(f), str) and msg[f]), None)
    if raw is None:
        return None
    key = msg.get("origin_id") or observer_key
    name = msg.get("origin") or msg.get("observer") or (key[:8] if key else topic)
    return {
        "raw": raw,
        "observer": str(name),
        "observer_key": key,
        "snr": _num(msg.get("SNR", msg.get("snr"))),
        "rssi": _num(msg.get("RSSI", msg.get("rssi"))),
    }


class MqttFeed:
    def __init__(self, source: MqttSource, ingest: Ingest):
        self.source = source
        self.ingest = ingest
        self.state = "connecting"
        self.error: str | None = None
        self.messages = 0
        self.client = None
        self.connected_at: float | None = None   # when the broker last accepted us (kept after a drop)
        self.down_since: float | None = None     # when the broker was last lost or refused us
        self.last_packet_at: float | None = None
        self._signs: dict[str, tuple[float | None, float | None]] = {}  # observer key -> (alive at, offline at)

    def info(self) -> dict[str, Any]:
        return {"name": self.source.name, "host": self.source.host, "port": self.source.port,
                "topics": self.source.topics, "state": self.state, "error": self.error,
                "messages": self.messages, "connected_at": self.connected_at, "down_since": self.down_since,
                "last_packet_at": self.last_packet_at}

    def observer_signs(self) -> dict[str, tuple[float | None, float | None]]:
        """For each observer key seen on this broker: when it last showed it was alive, and when it said offline."""
        return dict(self._signs)

    def _sign(self, topic: str, body: bytes, now: float) -> None:
        got = observer_sign(topic, body)
        if got is None:
            return
        key, online = got
        alive, offline = self._signs.get(key, (None, None))
        if key not in self._signs and len(self._signs) >= MAX_OBSERVER_SIGNS:
            return
        self._signs[key] = (now, offline) if online else (alive, now)

    def _went_down(self, error: str | None) -> None:
        if self.down_since is None:
            self.down_since = time.time()
        if error:
            self.error = error

    def start(self, loop: asyncio.AbstractEventLoop) -> None:
        import paho.mqtt.client as mqtt

        s = self.source
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"notoryx-ops-{int(time.time())}")
        if s.username:
            c.username_pw_set(s.username, s.password or None)
        if s.tls:
            c.tls_set()
        c.reconnect_delay_set(min_delay=2, max_delay=120)

        def on_connect(client, _ud, _flags, reason, _props=None):
            if getattr(reason, "is_failure", False):
                self.state = "error"
                self._went_down(str(reason))
                return
            self.state, self.error = "connected", None
            self.connected_at, self.down_since = time.time(), None
            for t in s.topics:
                client.subscribe(t)

        def on_disconnect(_client, _ud, _flags=None, reason=None, _props=None):
            self.state = "disconnected"
            self._went_down(str(reason) if reason is not None and getattr(reason, "is_failure", False) else None)

        def on_connect_fail(_client, _ud):
            # The broker can't be reached at all (refused, no route, DNS); paho keeps retrying.
            self.state = "error"
            self._went_down(f"Couldn't connect to {s.host}:{s.port}")

        def on_message(_client, _ud, msg):
            now = time.time()
            self._sign(msg.topic, msg.payload, now)
            parsed = parse_message(msg.topic, msg.payload)
            if parsed is None:
                return
            self.messages += 1
            self.last_packet_at = now
            loop.call_soon_threadsafe(self._handle, parsed)

        c.on_connect, c.on_disconnect, c.on_message = on_connect, on_disconnect, on_message
        c.on_connect_fail = on_connect_fail
        try:
            c.connect_async(s.host, s.port, keepalive=60)
            c.loop_start()
        except Exception as exc:  # noqa: BLE001
            self.state = "error"
            self._went_down(str(exc))
        self.client = c

    def _handle(self, p: dict[str, Any]) -> None:
        self.ingest.handle(p["raw"], p["observer"], f"mqtt:{self.source.name}", p.get("snr"), p.get("rssi"),
                           observer_key=p.get("observer_key"), dedupe=True)

    def stop(self) -> None:
        if self.client:
            self.client.loop_stop()
            self.client.disconnect()
