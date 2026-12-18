"""Direct messages through the station radio.

A message goes out with up to three tries; the third one floods after the radio forgets
its stored route. Each message moves through these states, and every change is pushed to
the dashboard as it happens:

    sending -> sent (the radio transmitted it; waiting for the ack) -> delivered | failed

While it is in the air the station also follows its echoes: repeaters passing it on are
heard by the station radio and, with MQTT or CoreScope sources, by observers across the
network. So a message shows "relayed by 3 repeaters, heard by 9 observers" next to the
tick, from real packets rather than a guess.

Incoming messages are fetched by the radio link and stored here. Replies from repeaters
to admin commands are left out: those belong to Fleet, not to a conversation.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from .ingest import Hub, Ingest
from .store import Store

log = logging.getLogger(__name__)

MAX_DM_TEXT = 150          # bytes; MeshCore fits 160 in one message
ECHO_WINDOW_S = 45         # how long after a send its echoes are counted
BIND_WINDOW_S = 15         # the first matching packet must come this soon to be taken as ours
STATES = ("sending", "sent", "delivered", "failed", "received")


def _row(r: dict[str, Any]) -> dict[str, Any]:
    r = dict(r)
    r["relays"] = json.loads(r.get("relays") or "[]")
    r["observers"] = json.loads(r.get("observers") or "[]")
    r["read"] = bool(r.get("read"))
    r["flood"] = bool(r.get("flood"))
    return r


class Messages:
    def __init__(self, store: Store, hub: Hub, ingest: Ingest, radio_getter):
        self.store = store
        self.hub = hub
        self._radio = radio_getter
        self._watch: dict[int, dict[str, Any]] = {}   # dm id -> echo tracking
        self._tasks: set[asyncio.Task] = set()
        ingest.listeners.append(self.on_packet)
        # A message still "sending" after a restart never finished: say so instead of spinning forever.
        store.x("UPDATE dms SET state = 'failed', error = 'The station restarted before it was delivered.'"
                " WHERE state IN ('sending', 'sent')")

    @property
    def radio(self):
        return self._radio()

    # ---- reading --------------------------------------------------------
    def get(self, dm_id: int) -> dict[str, Any] | None:
        r = self.store.one("SELECT * FROM dms WHERE id = ?", (dm_id,))
        return _row(r) if r else None

    def thread(self, key: str, limit: int = 300) -> list[dict[str, Any]]:
        rows = self.store.q("SELECT * FROM (SELECT * FROM dms WHERE contact_key = ? ORDER BY at DESC LIMIT ?) ORDER BY at",
                            (key.lower(), min(limit, 2000)))
        return [_row(r) for r in rows]

    def conversations(self) -> list[dict[str, Any]]:
        rows = self.store.q(
            "SELECT d.contact_key, d.text AS last_text, d.direction AS last_direction, d.state AS last_state,"
            " d.at AS last_at, (SELECT COUNT(*) FROM dms u WHERE u.contact_key = d.contact_key AND u.direction = 'in'"
            " AND u.read = 0) AS unread, n.name, n.node_type, n.last_seen"
            " FROM dms d LEFT JOIN nodes n ON n.public_key = d.contact_key"
            " WHERE d.id = (SELECT id FROM dms x WHERE x.contact_key = d.contact_key ORDER BY at DESC, id DESC LIMIT 1)"
            " ORDER BY d.at DESC"
        )
        for r in rows:
            if not r["name"] and len(r["contact_key"]) < 64:  # only a prefix known: find the node by it
                n = self.store.one("SELECT name, node_type FROM nodes WHERE public_key LIKE ? LIMIT 1",
                                   (r["contact_key"] + "%",))
                if n:
                    r["name"], r["node_type"] = n["name"], n["node_type"]
        return rows

    def unread(self) -> int:
        r = self.store.one("SELECT COUNT(*) AS n FROM dms WHERE direction = 'in' AND read = 0")
        return r["n"] if r else 0

    def mark_read(self, key: str) -> int:
        n = self.store.x("UPDATE dms SET read = 1 WHERE contact_key = ? AND direction = 'in' AND read = 0", (key.lower(),))
        if n:
            self.hub.publish({"type": "dm_read", "contact_key": key.lower(), "unread": self.unread()})
        return n

    # ---- changes --------------------------------------------------------
    def _update(self, dm_id: int, **fields) -> dict[str, Any] | None:
        if fields:
            cols = ", ".join(f"{k} = ?" for k in fields)
            vals = [json.dumps(v) if k in ("relays", "observers") else v for k, v in fields.items()]
            self.store.x(f"UPDATE dms SET {cols} WHERE id = ?", (*vals, dm_id))
        row = self.get(dm_id)
        if row:
            self.hub.publish({"type": "dm", "dm": row, "unread": self.unread()})
        return row

    def send(self, key: str, text: str, by: str | None = None) -> dict[str, Any]:
        """Queue a message and start sending it. Returns the new message right away."""
        key = key.lower()
        now = time.time()
        dm_id = self.store.ins(
            "INSERT INTO dms(contact_key, direction, text, at, sent_ts, state, sent_by) VALUES (?,?,?,?,?,?,?)",
            (key, "out", text, now, int(now), "sending", by),
        )
        row = self._update(dm_id)
        task = asyncio.get_running_loop().create_task(self._deliver(dm_id, key, text, int(now)))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return row

    async def _deliver(self, dm_id: int, key: str, text: str, ts: int) -> None:
        def progress(state: str, **kw) -> None:
            if state == "sent" and dm_id not in self._watch:
                self._watch[dm_id] = {"until": time.time() + ECHO_WINDOW_S, "bind_until": time.time() + BIND_WINDOW_S,
                                      "src": (self.radio.info().get("public_key") or "")[:2], "dest": key[:2],
                                      "hash": None, "relays": set(), "observers": set()}
            self._update(dm_id, state=state, **kw)

        try:
            await self.radio.send_dm(key, text, ts, progress)
        except Exception as exc:  # noqa: BLE001 - every failure ends as a failed message the user can see
            self._update(dm_id, state="failed", error=str(exc) or exc.__class__.__name__)
        finally:
            w = self._watch.get(dm_id)
            if w:
                # Keep counting echoes for the rest of the window, then let go.
                await asyncio.sleep(max(0.0, w["until"] - time.time()))
                self._watch.pop(dm_id, None)

    def on_packet(self, ev: dict[str, Any]) -> None:
        """Count the echoes of messages still in the air: the same encrypted packet heard again."""
        if not self._watch or ev.get("ptype") != "text":
            return
        now = time.time()
        for dm_id, w in list(self._watch.items()):
            if now > w["until"]:
                continue
            if w["hash"] is None:
                if now > w["bind_until"] or ev.get("src_hash") != w["src"] or ev.get("dest_hash") != w["dest"]:
                    continue
                w["hash"] = ev["hash"]
                self.store.x("UPDATE dms SET packet_hash = ? WHERE id = ?", (ev["hash"], dm_id))
            elif ev.get("hash") != w["hash"]:
                continue
            path = ev.get("path") or []
            before = (len(w["relays"]), len(w["observers"]))
            w["relays"].update(path)
            w["observers"].add(ev.get("observer"))
            if (len(w["relays"]), len(w["observers"])) != before:
                self._update(dm_id, relays=sorted(w["relays"]), observers=sorted(o for o in w["observers"] if o),
                             hops=max(len(path), (self.get(dm_id) or {}).get("hops") or 0))
            return

    def on_incoming(self, key: str, text: str, sent_ts: int | None, snr: float | None, hops: int | None) -> dict | None:
        key = key.lower()
        dup = self.store.one(
            "SELECT id FROM dms WHERE contact_key = ? AND direction = 'in' AND text = ? AND sent_ts IS ? LIMIT 1",
            (key, text, sent_ts),
        )
        if dup:
            return None  # a retry of a message we already have
        dm_id = self.store.ins(
            "INSERT INTO dms(contact_key, direction, text, at, sent_ts, state, snr, hops) VALUES (?,?,?,?,?,?,?,?)",
            (key, "in", text, time.time(), sent_ts, "received", snr, hops),
        )
        return self._update(dm_id)
