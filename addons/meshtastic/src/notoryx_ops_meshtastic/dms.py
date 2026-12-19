# SPDX-License-Identifier: GPL-3.0-only
"""Direct messages through the station's Meshtastic radio, with proof of delivery.

A direct message asks for an acknowledgement. The radio reports what really happened as
routing packets that answer the message's packet id, and each one moves the message on:

    sending -> sent (the radio took it) -> relayed -> delivered | failed | unconfirmed

- relayed: the station's own radio heard a neighbour pass it on (an "implicit ack"). It is on
  its way, but the recipient hasn't confirmed it yet.
- delivered: the recipient's node sent the acknowledgement back, with the round trip time.
- failed: the firmware gave up and said why (no route, no answer after retries, duty cycle...).
- unconfirmed: it was passed on, but no receipt came back in time. It may still have arrived.

Nothing is guessed: each state comes from a packet the radio reported.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)

MAX_DM_TEXT = 200          # bytes; Meshtastic fits about 230, leave room for the encryption overhead
RECEIPT_WAIT_S = 180       # after this, a message with no final answer stops waiting
BROADCAST = 0xFFFFFFFF
WAITING = ("sending", "sent", "relayed")

SCHEMA = """
CREATE TABLE IF NOT EXISTS mt_dms (
  id INTEGER PRIMARY KEY,
  at REAL NOT NULL,
  peer_num INTEGER NOT NULL,
  direction TEXT NOT NULL,
  text TEXT NOT NULL,
  state TEXT NOT NULL,
  error TEXT,
  packet_id INTEGER,
  reply_to INTEGER,
  hops INTEGER,
  snr REAL,
  rssi REAL,
  trip_ms INTEGER,
  ack_hops INTEGER,
  read INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS mt_dms_peer ON mt_dms(peer_num, at);
CREATE INDEX IF NOT EXISTS mt_dms_packet ON mt_dms(packet_id);
"""

# What the firmware's routing errors mean, in words an operator can act on.
REASONS = {
    "NO_ROUTE": "No route to that node. It may be out of range or switched off.",
    "GOT_NAK": "The recipient refused it.",
    "TIMEOUT": "The radio timed out.",
    "NO_INTERFACE": "The radio has no interface to send it on.",
    "MAX_RETRANSMIT": "No acknowledgement after the radio's retries.",
    "NO_CHANNEL": "The recipient doesn't have the channel this was sent on.",
    "TOO_LARGE": "Too long for one Meshtastic message.",
    "NO_RESPONSE": "No response from the recipient.",
    "DUTY_CYCLE_LIMIT": "The radio hit its duty-cycle limit. Wait a little and try again.",
    "BAD_REQUEST": "The radio refused the request.",
    "NOT_AUTHORIZED": "Not authorised.",
    "PKI_FAILED": "Encryption to that node failed.",
    "PKI_UNKNOWN_PUBKEY": "The recipient doesn't know this radio's key yet. Ask it to exchange node info.",
    "RATE_LIMIT_EXCEEDED": "The radio's rate limit was hit. Wait a little and try again.",
    "PKI_SEND_FAIL_PUBLIC_KEY": "This radio doesn't have the recipient's key yet.",
}


def _hops(packet: dict[str, Any]) -> int | None:
    start, limit = packet.get("hopStart"), packet.get("hopLimit")
    if start is None or limit is None:
        return None
    return max(0, int(start) - int(limit))


def _row(r: dict[str, Any]) -> dict[str, Any]:
    r = dict(r)
    r["read"] = bool(r.get("read"))
    r["peer_id"] = f"!{int(r['peer_num']):08x}"
    return r


class MeshtasticDms:
    def __init__(self, store, hub, link, clock: Callable[[], float] = time.time,
                 receipt_wait_s: float = RECEIPT_WAIT_S):
        self.store = store
        self.hub = hub
        self.link = link
        self.clock = clock
        self.receipt_wait_s = receipt_wait_s
        self._sent_at: dict[int, float] = {}       # dm id -> when the radio took it
        store.db.executescript(SCHEMA)
        # A message still waiting after a restart lost its answer: say so instead of spinning forever.
        store.x("UPDATE mt_dms SET state = 'unconfirmed', error = 'The station restarted before a receipt came back.'"
                " WHERE state = 'relayed'")
        store.x("UPDATE mt_dms SET state = 'failed', error = 'The station restarted before it was delivered.'"
                " WHERE state IN ('sending', 'sent')")

    # ---- reading ------------------------------------------------------------------
    def get(self, dm_id: int) -> dict[str, Any] | None:
        r = self.store.one("SELECT * FROM mt_dms WHERE id = ?", (dm_id,))
        return _row(r) if r else None

    def thread(self, peer_num: int, limit: int = 300) -> list[dict[str, Any]]:
        rows = self.store.q("SELECT * FROM (SELECT * FROM mt_dms WHERE peer_num = ? ORDER BY at DESC, id DESC LIMIT ?)"
                            " ORDER BY at, id", (peer_num, max(1, min(limit, 2000))))
        return [_row(r) for r in rows]

    def conversations(self) -> list[dict[str, Any]]:
        rows = self.store.q(
            "SELECT d.peer_num, d.text AS last_text, d.direction AS last_direction, d.state AS last_state, d.at AS last_at,"
            " (SELECT COUNT(*) FROM mt_dms u WHERE u.peer_num = d.peer_num AND u.direction = 'in' AND u.read = 0) AS unread"
            " FROM mt_dms d WHERE d.id = (SELECT id FROM mt_dms x WHERE x.peer_num = d.peer_num ORDER BY at DESC, id DESC LIMIT 1)"
            " ORDER BY d.at DESC")
        names = {n["num"]: n for n in self.link.nodes()} if self.link.connected else {}
        for r in rows:
            n = names.get(r["peer_num"]) or {}
            r["peer_id"] = f"!{int(r['peer_num']):08x}"
            r["name"] = n.get("long_name")
            r["last_heard"] = n.get("last_heard")
        return rows

    def unread(self) -> int:
        r = self.store.one("SELECT COUNT(*) n FROM mt_dms WHERE direction = 'in' AND read = 0")
        return int(r["n"]) if r else 0

    def mark_read(self, peer_num: int) -> None:
        self.store.x("UPDATE mt_dms SET read = 1 WHERE peer_num = ? AND direction = 'in' AND read = 0", (peer_num,))

    # ---- incoming -----------------------------------------------------------------
    def on_text(self, packet: dict[str, Any]) -> bool:
        """Keep a direct message addressed to the station radio. Returns whether it was one."""
        to, frm = packet.get("to"), packet.get("from")
        text = ((packet.get("decoded") or {}).get("text") or "").strip()
        me = self.link.my_num()
        if not text or not isinstance(frm, int) or to in (None, BROADCAST, "^all") or me is None or to != me:
            return False
        pid = packet.get("id")
        if pid is not None and self.store.one("SELECT 1 x FROM mt_dms WHERE direction = 'in' AND packet_id = ? AND peer_num = ?",
                                              (pid, frm)):
            return True  # the same packet heard twice
        self._insert(at=self.clock(), peer_num=frm, direction="in", text=text, state="received", packet_id=pid,
                     reply_to=(packet.get("decoded") or {}).get("replyId"), hops=_hops(packet),
                     snr=packet.get("rxSnr"), rssi=packet.get("rxRssi"))
        return True

    def on_routing(self, packet: dict[str, Any]) -> None:
        """An acknowledgement or error from the radio, for a message this station sent."""
        decoded = packet.get("decoded") or {}
        request_id = decoded.get("requestId")
        if request_id is None:
            return
        row = self.store.one("SELECT * FROM mt_dms WHERE direction = 'out' AND packet_id = ? ORDER BY id DESC LIMIT 1",
                             (request_id,))
        if not row or row["state"] not in WAITING:
            return
        reason = (decoded.get("routing") or {}).get("errorReason") or "NONE"
        if reason != "NONE":
            self._update(row["id"], state="failed", error=REASONS.get(reason, reason.replace("_", " ").capitalize() + "."))
        elif packet.get("from") == row["peer_num"]:
            sent_at = self._sent_at.pop(row["id"], None)
            trip = int((self.clock() - sent_at) * 1000) if sent_at is not None else None
            self._update(row["id"], state="delivered", error=None, trip_ms=trip, ack_hops=_hops(packet))
        elif row["state"] != "relayed":
            self._update(row["id"], state="relayed")

    # ---- outgoing -----------------------------------------------------------------
    async def send(self, peer_num: int, text: str, reply_to: int | None = None) -> dict[str, Any]:
        """Send a direct message. Raises RuntimeError when the radio can't take it."""
        dm_id = self._insert(at=self.clock(), peer_num=peer_num, direction="out", text=text, state="sending",
                             reply_to=reply_to)
        try:
            packet_id = await asyncio.to_thread(self.link.send_direct, text, peer_num, reply_to)
        except Exception as exc:
            self._update(dm_id, state="failed", error=str(exc) or "The radio didn't take it.")
            raise RuntimeError(str(exc) or "The radio didn't take it.") from exc
        self._sent_at[dm_id] = self.clock()
        self._update(dm_id, state="sent", packet_id=packet_id)
        try:
            asyncio.get_running_loop().call_later(self.receipt_wait_s, self.give_up, dm_id)
        except RuntimeError:  # pragma: no cover - no loop outside the station
            pass
        return self.get(dm_id) or {}

    def give_up(self, dm_id: int) -> None:
        """Stop waiting for a receipt that never came."""
        row = self.get(dm_id)
        if not row or row["state"] not in ("sent", "relayed"):
            return
        self._sent_at.pop(dm_id, None)
        if row["state"] == "relayed":
            self._update(dm_id, state="unconfirmed",
                         error="It was passed on, but no receipt came back. It may still have arrived.")
        else:
            self._update(dm_id, state="failed", error="No answer from the mesh. The recipient may be out of range.")

    # ---- storage ------------------------------------------------------------------
    def _insert(self, **row: Any) -> int:
        cols = ", ".join(row)
        dm_id = self.store.ins(f"INSERT INTO mt_dms({cols}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
        self._publish(dm_id)
        return dm_id

    def _update(self, dm_id: int, **changes: Any) -> None:
        sets = ", ".join(f"{k} = ?" for k in changes)
        self.store.x(f"UPDATE mt_dms SET {sets} WHERE id = ?", (*changes.values(), dm_id))
        self._publish(dm_id)

    def _publish(self, dm_id: int) -> None:
        row = self.get(dm_id)
        if row:
            self.hub.publish({"type": "mt_dm", "dm": row})
