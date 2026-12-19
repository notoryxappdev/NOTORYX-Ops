"""Reticulum add-on for NOTORYX Ops.

Gives the station a Reticulum address and LXMF direct messages: peers heard on the local
network (or a Reticulum hub you name) are listed, and every message you send shows whether
the recipient's delivery proof came back.

Reticulum and LXMF themselves run in a worker process (see worker.py), so Go dark can stop
them completely. They are installed from PyPI under the Reticulum License; this package's own
code is MIT. Off until an admin turns it on.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from pathlib import Path
from typing import Any

from .runner import WorkerRunner

log = logging.getLogger(__name__)

__version__ = "0.1.0"

SCHEMA = """
CREATE TABLE IF NOT EXISTS rn_peers (
  hash TEXT PRIMARY KEY,
  name TEXT,
  hops INTEGER,
  first_heard REAL NOT NULL,
  last_heard REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS rn_dms (
  id INTEGER PRIMARY KEY,
  at REAL NOT NULL,
  peer TEXT NOT NULL,
  direction TEXT NOT NULL,
  text TEXT NOT NULL,
  state TEXT NOT NULL,
  error TEXT,
  msg_hash TEXT,
  rssi REAL,
  snr REAL,
  delivered_at REAL,
  read INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS rn_dms_peer ON rn_dms(peer, at);
"""

HASH = re.compile(r"^[0-9a-f]{32}$")
HUB = re.compile(r"^[A-Za-z0-9.\-]{1,253}:\d{1,5}$")
WAITING = ("sending", "finding_path", "sent")


def valid_hub(hub: str) -> bool:
    return bool(HUB.match(hub)) and 0 < int(hub.rsplit(":", 1)[1]) < 65536


class ReticulumAddon:
    id = "reticulum"
    name = "Reticulum"
    version = __version__
    license = "MIT"

    def __init__(self, ctx, runner_factory=WorkerRunner, clock=time.time):
        self.ctx = ctx
        self.station = ctx.station
        self.settings = ctx.settings
        self.settings.setdefault("enabled", False)
        self.settings.setdefault("name", "NOTORYX Ops station")
        self.settings.setdefault("local", True)
        self.settings.setdefault("tcp", [])
        self.settings.setdefault("announce_every_s", 1800)
        self.store = self.station.store
        self.store.db.executescript(SCHEMA)
        self.clock = clock
        self.runner = runner_factory(self._on_event)
        self.state = "off"
        self.error: str | None = None
        self.address: str | None = None
        self.interfaces: list[dict[str, Any]] = []
        self.stamped: bool | None = None
        self.sent_times: list[float] = []
        self._stopping = False
        self._announcer: asyncio.Task | None = None
        self._retry: asyncio.TimerHandle | None = None
        self.data_dir = Path(self.station.cfg.data_dir) / "reticulum"
        # Messages that were on their way when the station stopped can't be followed any more.
        self.store.x("UPDATE rn_dms SET state = 'failed', error = ? WHERE state IN ('sending', 'finding_path', 'sent')",
                     ("The station restarted before a delivery proof came back.",))
        from .api import router

        self.router = router(self)

    # ---- lifecycle ------------------------------------------------------------------
    def is_dark(self) -> bool:
        dark = getattr(self.station, "dark", None)
        return bool(dark is not None and dark.active)

    def start(self) -> None:
        asyncio.ensure_future(self.bring_up())

    def stop(self) -> None:
        asyncio.ensure_future(self.take_down("off"))

    async def on_dark(self, dark: bool) -> None:
        if dark:
            await self.take_down("dark")
        else:
            await self.bring_up()

    async def bring_up(self) -> None:
        if not self.settings.get("enabled"):
            self._set_state("off")
            return
        if self.is_dark():
            self._set_state("dark")
            return
        if self.runner.running:
            return
        self._stopping = False
        self.error = None
        self._set_state("starting")
        interfaces = None if self.settings.get("config_dir") else {
            "local": bool(self.settings.get("local")), "tcp": [h for h in self.settings.get("tcp") or [] if valid_hub(h)]}
        try:
            await self.runner.start({
                "op": "start", "configdir": str(self.settings.get("config_dir") or self.data_dir / "config"),
                "storagedir": str(self.data_dir / "storage"), "name": str(self.settings.get("name") or "NOTORYX Ops station"),
                "interfaces": interfaces})
        except Exception as exc:  # noqa: BLE001
            self.error = f"Couldn't start Reticulum: {exc}"
            self._set_state("stopped")

    async def take_down(self, state: str) -> None:
        self._stopping = True
        if self._retry is not None:
            self._retry.cancel()
            self._retry = None
        if self._announcer is not None:
            self._announcer.cancel()
            self._announcer = None
        await self.runner.stop()
        self._fail_waiting("Reticulum was stopped before a delivery proof came back.")
        self.interfaces = []
        self._set_state(state)

    async def restart(self) -> None:
        await self.take_down("off")
        await self.bring_up()

    def _set_state(self, state: str) -> None:
        self.state = state
        self.station.hub.publish({"type": "rn_status", "status": self.status()})

    def status(self) -> dict[str, Any]:
        return {"state": self.state, "enabled": bool(self.settings.get("enabled")), "address": self.address,
                "name": self.settings.get("name"), "local": bool(self.settings.get("local")),
                "tcp": list(self.settings.get("tcp") or []), "own_config": bool(self.settings.get("config_dir")),
                "error": self.error, "interfaces": self.interfaces, "announce_ready": self.stamped, "dark": self.is_dark()}

    def info(self) -> dict[str, Any]:
        return {"state": self.state, "address": self.address}

    def flows(self) -> list[dict[str, Any]]:
        hubs = ", ".join(self.settings.get("tcp") or []) or "none"
        return [{"id": "lxmf", "name": "Reticulum direct messages",
                 "sends": "The station's Reticulum address, public key and name (announced every "
                          f"{int(self.settings.get('announce_every_s') or 1800) // 60} min), and the messages you send, "
                          "end-to-end encrypted. Over the local network"
                          f"{' (multicast discovery)' if self.settings.get('local') else ' (off)'}; hubs: {hubs}.",
                 "radio_data": True, "on": bool(self.settings.get("enabled")), "setting": "Messages › Reticulum"}]

    # ---- worker events --------------------------------------------------------------
    def _on_event(self, ev: dict[str, Any]) -> None:
        kind = ev.get("ev")
        if kind == "ready":
            self.address = ev.get("address")
            self._set_state("running")
            self._announcer = asyncio.ensure_future(self._announce_loop())
            asyncio.ensure_future(self._ask_status())
        elif kind == "peer":
            self.on_peer(ev)
        elif kind == "message":
            self.on_message(ev)
        elif kind == "delivery":
            self.on_delivery(ev)
        elif kind == "status":
            self.interfaces = list(ev.get("interfaces") or [])
            self.stamped = ev.get("stamped")
            self.station.hub.publish({"type": "rn_status", "status": self.status()})
        elif kind == "error":
            if ev.get("code") == "runtime_missing":
                self.error = "Reticulum isn't installed. Install the add-on with its requirements (rns and lxmf)."
                self._stopping = True
            else:
                self.error = str(ev.get("message") or "Reticulum reported an error.")
            log.warning("Reticulum: %s", self.error)
        elif kind == "exit":
            self._on_exit(ev.get("code"))

    def _on_exit(self, code: Any) -> None:
        if self._announcer is not None:
            self._announcer.cancel()
            self._announcer = None
        self._fail_waiting("Reticulum stopped before a delivery proof came back.")
        if self._stopping:
            return
        self.error = self.error or f"Reticulum stopped unexpectedly (exit code {code}). Trying again in 30 s."
        self._set_state("stopped")
        loop = asyncio.get_running_loop()
        self._retry = loop.call_later(30, lambda: asyncio.ensure_future(self.bring_up()))

    async def _announce_loop(self) -> None:
        while True:
            try:
                await self.announce()
            except RuntimeError:
                return
            await asyncio.sleep(max(60, int(self.settings.get("announce_every_s") or 1800)))

    async def _ask_status(self) -> None:
        try:
            await self.runner.send({"op": "status"})
        except RuntimeError:
            pass

    async def announce(self) -> None:
        if self.is_dark():
            raise RuntimeError("The station is dark, so it isn't announcing. An admin can turn that off with Go live.")
        if self.state != "running":
            raise RuntimeError("Reticulum isn't running.")
        await self.runner.send({"op": "announce"})

    # ---- peers ----------------------------------------------------------------------
    def on_peer(self, ev: dict[str, Any]) -> None:
        h = str(ev.get("hash") or "").lower()
        if not HASH.match(h):
            return
        now = self.clock()
        name = (str(ev.get("name") or "").strip() or None)
        self.store.x("INSERT INTO rn_peers(hash, name, hops, first_heard, last_heard) VALUES (?, ?, ?, ?, ?) "
                     "ON CONFLICT(hash) DO UPDATE SET name = COALESCE(excluded.name, rn_peers.name), "
                     "hops = excluded.hops, last_heard = excluded.last_heard",
                     (h, name[:64] if name else None, ev.get("hops"), now, now))
        self.station.hub.publish({"type": "rn_peer", "peer": self.peer(h)})

    def peer(self, h: str) -> dict[str, Any] | None:
        row = self.store.one("SELECT * FROM rn_peers WHERE hash = ?", (h,))
        return dict(row) if row else None

    def peers(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.store.q("SELECT * FROM rn_peers ORDER BY last_heard DESC LIMIT 500")]

    # ---- messages -------------------------------------------------------------------
    def get(self, dm_id: int) -> dict[str, Any] | None:
        row = self.store.one("SELECT * FROM rn_dms WHERE id = ?", (dm_id,))
        return self._view(row) if row else None

    def _view(self, row: Any) -> dict[str, Any]:
        d = dict(row)
        d["read"] = bool(d["read"])
        return d

    def thread(self, peer: str) -> list[dict[str, Any]]:
        rows = self.store.q("SELECT * FROM (SELECT * FROM rn_dms WHERE peer = ? ORDER BY at DESC, id DESC LIMIT 500) "
                            "ORDER BY at, id", (peer,))
        return [self._view(r) for r in rows]

    def conversations(self) -> list[dict[str, Any]]:
        rows = self.store.q(
            "SELECT d.peer, d.text AS last_text, d.direction AS last_direction, d.state AS last_state, d.at AS last_at, "
            "(SELECT COUNT(*) FROM rn_dms u WHERE u.peer = d.peer AND u.read = 0) AS unread, p.name, p.last_heard "
            "FROM rn_dms d LEFT JOIN rn_peers p ON p.hash = d.peer "
            "WHERE d.id = (SELECT id FROM rn_dms x WHERE x.peer = d.peer ORDER BY at DESC, id DESC LIMIT 1) "
            "ORDER BY d.at DESC")
        return [dict(r) for r in rows]

    def unread(self) -> int:
        row = self.store.one("SELECT COUNT(*) AS n FROM rn_dms WHERE read = 0")
        return int(row["n"]) if row else 0

    def mark_read(self, peer: str) -> None:
        self.store.x("UPDATE rn_dms SET read = 1 WHERE peer = ? AND read = 0", (peer,))
        self.station.hub.publish({"type": "rn_read", "peer": peer})

    def _insert(self, **row: Any) -> dict[str, Any]:
        cols = ", ".join(row)
        dm_id = self.store.ins(f"INSERT INTO rn_dms({cols}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
        dm = self.get(dm_id)
        self.station.hub.publish({"type": "rn_dm", "dm": dm})
        return dm

    def _update(self, dm_id: int, **changes: Any) -> dict[str, Any] | None:
        sets = ", ".join(f"{k} = ?" for k in changes)
        self.store.x(f"UPDATE rn_dms SET {sets} WHERE id = ?", (*changes.values(), dm_id))
        dm = self.get(dm_id)
        if dm:
            self.station.hub.publish({"type": "rn_dm", "dm": dm})
        return dm

    def _fail_waiting(self, why: str) -> None:
        for r in self.store.q("SELECT id FROM rn_dms WHERE state IN ('sending', 'finding_path', 'sent')"):
            self._update(r["id"], state="failed", error=why)

    def on_message(self, ev: dict[str, Any]) -> None:
        peer = str(ev.get("from") or "").lower()
        text = str(ev.get("text") or "").strip()
        if not HASH.match(peer) or not text:
            return
        msg_hash = str(ev.get("hash") or "") or None
        if msg_hash and self.store.one("SELECT id FROM rn_dms WHERE msg_hash = ? AND peer = ?", (msg_hash, peer)):
            return  # the same message delivered twice
        if ev.get("name"):
            self.on_peer({"hash": peer, "name": ev.get("name"), "hops": (self.peer(peer) or {}).get("hops")})
        self._insert(at=self.clock(), peer=peer, direction="in", text=text[:4000], state="received",
                     msg_hash=msg_hash, rssi=ev.get("rssi"), snr=ev.get("snr"), read=0)
        emergency = getattr(self.station, "emergency", None)
        if emergency is not None:
            try:
                name = (self.peer(peer) or {}).get("name") or peer[:8]
                emergency.on_text("direct", name, text, sender_key=peer, network="reticulum")
            except Exception:  # noqa: BLE001 - a check-in we can't read must not lose the message
                log.exception("couldn't read a Reticulum check-in or SOS")

    def on_delivery(self, ev: dict[str, Any]) -> None:
        try:
            dm_id = int(ev.get("id"))
        except (TypeError, ValueError):
            return
        dm = self.get(dm_id)
        state = ev.get("state")
        if dm is None or dm["state"] not in WAITING or state not in ("finding_path", "sent", "delivered", "failed"):
            return
        if state == "delivered":
            self._update(dm_id, state="delivered", delivered_at=self.clock(), error=None)
        elif state == "failed":
            self._update(dm_id, state="failed", error=ev.get("reason") or "Not delivered.")
        elif dm["state"] != "sent" or state == "sent":  # a late "finding path" never undoes "sent"
            self._update(dm_id, state=state)

    async def send(self, peer: str, text: str) -> dict[str, Any]:
        if self.is_dark():
            raise RuntimeError("The station is dark, so it isn't sending. An admin can turn that off with Go live.")
        if self.state != "running":
            raise RuntimeError("Reticulum isn't running." + (f" {self.error}" if self.error else ""))
        dm = self._insert(at=self.clock(), peer=peer, direction="out", text=text, state="sending", read=1)
        try:
            await self.runner.send({"op": "send", "id": str(dm["id"]), "dest": peer, "text": text})
        except Exception as exc:  # noqa: BLE001
            return self._update(dm["id"], state="failed", error=f"Couldn't hand it to Reticulum: {exc}")
        return dm


def addon(ctx):
    return ReticulumAddon(ctx)
