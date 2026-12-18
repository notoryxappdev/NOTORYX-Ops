"""SOS alarms and the team status board.

Both are built from the check-in and SOS messages the NOTORYX phone apps send (see fieldmsg.py),
heard on any channel the station can read, as a direct message to the station radio, or through
the Meshtastic add-on.

SOS alarms
    An SOS (or an open check-in that says "Need help") raises an alarm that every open dashboard
    shows full screen until an operator acknowledges it. The acknowledgement is kept with who and
    when. The apps repeat an SOS every few minutes; repeats from the same sender update the one
    alarm (latest position, battery, count) instead of stacking, and keep doing so quietly after
    the acknowledgement while they keep arriving. An SOS that starts again after REPEAT_WINDOW_S of
    silence is a new alarm. An "All clear" from the sender is shown on the alarm but does not close
    it: an operator still acknowledges it.

    Each alarm goes once to the alert channels (Discord, ntfy, webhook), again if a later repeat is
    the first to carry a position, and once more for the all clear. While the station is dark
    nothing is sent; an alarm still unacknowledged at "Go live" is sent then.

Status board
    The latest check-in per team member, and an overdue warning when a team has a check-in interval
    and a member hasn't checked in within it. Time before the interval was set doesn't count, so
    nobody is overdue the moment it is turned on.

Sender names on a channel are claims, not proof: anyone holding the channel key can send any name.
"""

from __future__ import annotations

import time
from typing import Any

from . import fieldmsg
from .store import Store

REPEAT_WINDOW_S = 30 * 60   # the apps repeat every 5 to 15 minutes; a longer gap is a new SOS
SAME_CHECKIN_S = 10 * 60    # the same check-in heard on a channel and as a direct message
TWIN_WINDOW_S = 3600        # an open check-in's 16 bit id is only unique for a while
WATCH_CHOICES = (0, 15, 30, 60, 120, 240, 480, 720, 1440)

SCHEMA = """
CREATE TABLE IF NOT EXISTS sos_alarms (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL DEFAULT 'sos',      -- 'sos', or 'help' for an open check-in that says Need help
  sender TEXT NOT NULL,                  -- the name as heard (a claim, not proof)
  sender_key TEXT,                       -- public key or its prefix, or a Meshtastic node id, when known
  channel TEXT,                          -- channel it was last heard on, or 'direct'
  network TEXT NOT NULL DEFAULT 'meshcore',
  first_at REAL NOT NULL,
  last_at REAL NOT NULL,
  count INTEGER NOT NULL DEFAULT 1,
  last_stamp TEXT,                       -- the sender's own time on the last message, to spot one message heard twice
  lat REAL,
  lon REAL,
  position_at REAL,
  position_stale INTEGER NOT NULL DEFAULT 0,
  battery INTEGER,
  text TEXT NOT NULL DEFAULT '',
  all_clear_at REAL,
  acked_at REAL,
  acked_by TEXT,
  ack_note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS sos_open ON sos_alarms(acked_at, last_at);

CREATE TABLE IF NOT EXISTS checkins (
  id INTEGER PRIMARY KEY,
  at REAL NOT NULL,
  sender TEXT NOT NULL,
  sender_key TEXT,
  channel TEXT,
  network TEXT NOT NULL DEFAULT 'meshcore',
  status TEXT NOT NULL,
  label TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  stamp TEXT,
  twin_id TEXT,
  lat REAL,
  lon REAL,
  position_stale INTEGER NOT NULL DEFAULT 0,
  battery INTEGER,
  text TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS checkins_sender ON checkins(sender, at);
CREATE INDEX IF NOT EXISTS checkins_key ON checkins(sender_key, at);

CREATE TABLE IF NOT EXISTS team_watch (
  team_id INTEGER PRIMARY KEY,
  minutes INTEGER NOT NULL,
  since REAL NOT NULL
);
"""


def _where(lat: float | None, lon: float | None, stale: bool = False) -> str:
    if lat is None or lon is None:
        return "no position"
    return f"at {lat:.5f},{lon:.5f}" + (" (the radio's last advertised position, may be old)" if stale else "")


class Emergency:
    def __init__(self, store: Store, hub=None, alerts=None, field=None):
        self.store = store
        self.hub = hub
        self.alerts = alerts
        self.field = field
        store.db.executescript(SCHEMA)

    def _publish(self, ev: dict[str, Any]) -> None:
        if self.hub:
            self.hub.publish(ev)

    # ---- incoming text ------------------------------------------------------------
    def on_text(self, channel: str | None, sender: str | None, text: str, at: float | None = None,
                sender_key: str | None = None, network: str = "meshcore") -> str | None:
        """Look at one received message. Returns 'sos', 'all_clear', 'checkin' or None."""
        p = fieldmsg.parse(text)
        if not p:
            return None
        at = at or time.time()
        key = (sender_key or "").lower() or None
        if key is None and sender and network == "meshcore":
            rows = self.store.q("SELECT public_key FROM nodes WHERE name = ?", (sender,))
            key = rows[0]["public_key"] if len(rows) == 1 else None
        name = " ".join((sender or "").split())[:60] or (key[:8] if key else "Unknown sender")
        fresh = self._add_checkin(p, name, key, channel, network, at, text)
        if p["lat"] is not None and self.field is not None and fresh:
            self.field.add_position(name, key if key and len(key) == 64 else None, p["lat"], p["lon"], at)
        if p["kind"] == "all_clear":
            self._all_clear(name, key, at)
        elif p["status"] in fieldmsg.URGENT:
            self._alarm(p, name, key, channel, network, at, text)
        if fresh:
            self._publish({"type": "checkin", "sender": name, "status": p["status"]})
        return p["kind"] if p["kind"] != "checkin" or fresh else None

    def _add_checkin(self, p, name, key, channel, network, at, text) -> bool:
        """Store a check-in unless it is one already heard (another channel, a direct copy, its data twin)."""
        if p["twin_id"]:
            dup = self.store.one("SELECT 1 x FROM checkins WHERE twin_id = ? AND at >= ?", (p["twin_id"], at - TWIN_WINDOW_S))
        else:
            dup = self.store.one(
                "SELECT 1 x FROM checkins WHERE sender = ? COLLATE NOCASE AND status = ? AND stamp IS ? AND at >= ?",
                (name, p["status"], p["stamp"], at - SAME_CHECKIN_S))
        if dup:
            return False
        self.store.ins(
            "INSERT INTO checkins(at, sender, sender_key, channel, network, status, label, note, stamp, twin_id, lat, lon,"
            " position_stale, battery, text) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (at, name, key, channel, network, p["status"], p["label"], p["note"], p["stamp"], p["twin_id"], p["lat"],
             p["lon"], int(p["position_stale"]), p["battery"], text[:300]))
        return True

    # ---- SOS alarms -----------------------------------------------------------------
    def _latest_alarm(self, name: str, key: str | None) -> dict[str, Any] | None:
        if key:
            return self.store.one(
                "SELECT * FROM sos_alarms WHERE sender_key = ? OR (sender_key IS NULL AND sender = ? COLLATE NOCASE)"
                " ORDER BY last_at DESC LIMIT 1", (key, name))
        return self.store.one("SELECT * FROM sos_alarms WHERE sender = ? COLLATE NOCASE ORDER BY last_at DESC LIMIT 1", (name,))

    def _alarm(self, p, name, key, channel, network, at, text) -> None:
        kind = "sos" if p["status"] == "sos" else "help"
        a = self._latest_alarm(name, key)
        if (a and a["acked_at"] is not None and a["all_clear_at"] is not None
                and p["stamp"] is not None and p["stamp"] == a["last_stamp"]):
            return  # a late copy of the SOS that was already acknowledged and called off
        # An acknowledged alarm takes repeats quietly, but not once its sender has sent an all clear:
        # help asked for again after that is a new emergency.
        if a and (a["acked_at"] is None or (a["all_clear_at"] is None and at - a["last_at"] <= REPEAT_WINDOW_S)):
            # Heard twice (a second channel, or the direct copy): same words, same sender's clock.
            twice = p["stamp"] is not None and p["stamp"] == a["last_stamp"] and a["all_clear_at"] is None
            got_position = a["lat"] is None and p["lat"] is not None
            again = a["all_clear_at"] is not None and not twice
            self.store.x(
                "UPDATE sos_alarms SET last_at = ?, count = count + ?, last_stamp = COALESCE(?, last_stamp), channel = ?,"
                " kind = ?, sender_key = COALESCE(sender_key, ?), text = ?, all_clear_at = NULL,"
                " lat = COALESCE(?, lat), lon = COALESCE(?, lon), position_at = CASE WHEN ? IS NULL THEN position_at ELSE ? END,"
                " position_stale = CASE WHEN ? IS NULL THEN position_stale ELSE ? END, battery = COALESCE(?, battery)"
                " WHERE id = ?",
                (max(at, a["last_at"]), 0 if twice else 1, p["stamp"], channel,
                 "sos" if "sos" in (kind, a["kind"]) else "help", key, text[:300],
                 p["lat"], p["lon"], p["lat"], at, p["lat"], int(p["position_stale"]), p["battery"], a["id"]))
            aid, event = a["id"], "repeat"
            if a["acked_at"] is None and self.alerts is not None:
                if again:
                    self.alerts.sos_update(aid, f"SOS again from {name}, {_where(p['lat'], p['lon'], p['position_stale'])}")
                elif got_position:
                    self.alerts.sos_update(aid, f"SOS from {name} now has a position: {_where(p['lat'], p['lon'], p['position_stale'])}")
        else:
            aid = self.store.ins(
                "INSERT INTO sos_alarms(kind, sender, sender_key, channel, network, first_at, last_at, last_stamp, lat, lon,"
                " position_at, position_stale, battery, text) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (kind, name, key, channel, network, at, at, p["stamp"], p["lat"], p["lon"],
                 at if p["lat"] is not None else None, int(p["position_stale"]), p["battery"], text[:300]))
            event = "new"
            if self.alerts is not None:
                what = "SOS" if kind == "sos" else "Need help"
                battery = f", battery {p['battery']}%" if p["battery"] is not None else ""
                self.alerts.sos_raise(aid, f"{what} from {name}, {_where(p['lat'], p['lon'], p['position_stale'])}{battery}."
                                           " Acknowledge it on the dashboard.")
        self._publish({"type": "sos", "id": aid, "event": event})

    def _all_clear(self, name: str, key: str | None, at: float) -> None:
        a = self._latest_alarm(name, key)
        if not a or a["all_clear_at"] is not None or (a["acked_at"] is not None and at - a["last_at"] > REPEAT_WINDOW_S):
            return
        self.store.x("UPDATE sos_alarms SET all_clear_at = ? WHERE id = ?", (at, a["id"]))
        if self.alerts is not None and a["acked_at"] is None:
            self.alerts.sos_update(a["id"], f"All clear from {name}: they say they are safe.")
        self._publish({"type": "sos", "id": a["id"], "event": "all_clear"})

    def alarms(self, open_only: bool = False, hours: float = 72) -> list[dict[str, Any]]:
        """Alarms newest first. Unacknowledged ones are always included, however old."""
        if open_only:
            rows = self.store.q("SELECT * FROM sos_alarms WHERE acked_at IS NULL ORDER BY last_at DESC")
        else:
            rows = self.store.q("SELECT * FROM sos_alarms WHERE acked_at IS NULL OR last_at >= ? ORDER BY last_at DESC LIMIT 200",
                                (time.time() - hours * 3600,))
        for r in rows:
            r["open"] = r["acked_at"] is None
        return rows

    def acknowledge(self, alarm_id: int, by: str, note: str = "") -> dict[str, Any] | None:
        """Record who acknowledged an alarm and when. Returns it, or None when there is no such alarm.

        The first acknowledgement stands: a second one changes nothing.
        """
        a = self.store.one("SELECT * FROM sos_alarms WHERE id = ?", (alarm_id,))
        if not a:
            return None
        if a["acked_at"] is None:
            self.store.x("UPDATE sos_alarms SET acked_at = ?, acked_by = ?, ack_note = ? WHERE id = ? AND acked_at IS NULL",
                         (time.time(), by, " ".join((note or "").split())[:200], alarm_id))
            self.store.audit("sos_acknowledge", {"id": alarm_id, "sender": a["sender"], "by": by})
            if self.alerts is not None:
                self.alerts.sos_resolve(alarm_id)
            self._publish({"type": "sos", "id": alarm_id, "event": "acknowledged"})
            a = self.store.one("SELECT * FROM sos_alarms WHERE id = ?", (alarm_id,))
        a["open"] = False
        return a

    # ---- status board ---------------------------------------------------------------
    def watch(self, team_id: int) -> dict[str, Any]:
        w = self.store.one("SELECT minutes, since FROM team_watch WHERE team_id = ?", (team_id,))
        return w or {"minutes": 0, "since": None}

    def set_watch(self, team_id: int, minutes: int) -> dict[str, Any]:
        """Set a team's check-in interval in minutes; 0 turns the overdue warning off."""
        if not self.store.one("SELECT 1 x FROM teams WHERE id = ?", (team_id,)):
            raise ValueError("No such team.")
        if minutes not in WATCH_CHOICES:
            raise ValueError("Pick a check-in interval from the list.")
        if minutes == 0:
            self.store.x("DELETE FROM team_watch WHERE team_id = ?", (team_id,))
        else:
            self.store.x("INSERT INTO team_watch(team_id, minutes, since) VALUES (?,?,?)"
                         " ON CONFLICT(team_id) DO UPDATE SET minutes = excluded.minutes, since = excluded.since",
                         (team_id, minutes, time.time()))
        return self.watch(team_id)

    def _latest_checkin(self, public_key: str | None, names: list[str]) -> dict[str, Any] | None:
        names = [n for n in dict.fromkeys(names) if n]
        clauses, args = [], []
        if public_key:
            # A direct message only gives the first bytes of the sender's key.
            clauses.append("(sender_key IS NOT NULL AND length(sender_key) >= 12 AND ? LIKE sender_key || '%')")
            args.append(public_key)
        if names:
            clauses.append(f"sender COLLATE NOCASE IN ({','.join('?' * len(names))})")
            args += names
        if not clauses:
            return None
        return self.store.one(f"SELECT * FROM checkins WHERE {' OR '.join(clauses)} ORDER BY at DESC LIMIT 1", args)

    @staticmethod
    def _entry(c: dict[str, Any] | None) -> dict[str, Any]:
        if not c:
            return {"status": None, "label": None, "note": "", "at": None, "lat": None, "lon": None,
                    "position_stale": False, "battery": None, "channel": None, "network": None, "urgent": False}
        return {"status": c["status"], "label": fieldmsg.STATUS_LABELS.get(c["status"], c["label"])
                if c["status"] != "other" else c["label"], "note": c["note"], "at": c["at"], "lat": c["lat"],
                "lon": c["lon"], "position_stale": bool(c["position_stale"]), "battery": c["battery"],
                "channel": c["channel"], "network": c["network"], "urgent": c["status"] in fieldmsg.URGENT}

    def board(self, now: float | None = None, others_hours: float = 24) -> dict[str, Any]:
        """Every team with each member's latest check-in, plus recent check-ins from anyone else."""
        now = now or time.time()
        teams, seen_ids = [], set()
        for t in self.store.q("SELECT id, name FROM teams ORDER BY name"):
            w = self.watch(t["id"])
            members = []
            for m in self.store.q(
                    "SELECT m.public_key, m.label, n.name AS node_name, n.last_seen FROM team_members m"
                    " LEFT JOIN nodes n ON n.public_key = m.public_key WHERE m.team_id = ?", (t["id"],)):
                c = self._latest_checkin(m["public_key"], [m["label"], m["node_name"]])
                if c:
                    seen_ids.add(c["id"])
                e = self._entry(c)
                overdue, late_s = False, None
                if w["minutes"]:
                    since = max(e["at"] or 0, w["since"])
                    late_s = now - since - w["minutes"] * 60
                    overdue = late_s >= 0
                members.append({"public_key": m["public_key"],
                                "name": m["label"] or m["node_name"] or m["public_key"][:8],
                                "last_heard": m["last_seen"], **e, "overdue": overdue,
                                "overdue_s": late_s if overdue else None})
            # Whoever needs attention first: help, then overdue, then the oldest check-in.
            members.sort(key=lambda r: (not r["urgent"], not r["overdue"], r["at"] or 0, r["name"].lower()))
            teams.append({"id": t["id"], "name": t["name"], "checkin_minutes": w["minutes"], "watch_since": w["since"],
                          "members": members, "urgent": sum(r["urgent"] for r in members),
                          "overdue": sum(r["overdue"] for r in members)})
        member_names = {r["name"].lower() for t in teams for r in t["members"]}
        others = []
        for c in self.store.q(
                "SELECT c.* FROM checkins c JOIN (SELECT lower(sender) s, MAX(at) t FROM checkins WHERE at >= ? GROUP BY lower(sender)) l"
                " ON lower(c.sender) = l.s AND c.at = l.t ORDER BY c.at DESC LIMIT 100", (now - others_hours * 3600,)):
            if c["id"] in seen_ids or c["sender"].lower() in member_names:
                continue
            others.append({"name": c["sender"], "public_key": c["sender_key"], **self._entry(c)})
        return {"now": now, "teams": teams, "others": others, "choices": list(WATCH_CHOICES),
                "labels": fieldmsg.STATUS_LABELS}

    def check_overdue(self, now: float | None = None) -> list[str]:
        """Raise an alert for each overdue team member and clear it when they check in. Returns who is overdue."""
        late: dict[str, str] = {}
        for t in self.board(now)["teams"]:
            for m in t["members"]:
                if m["overdue"]:
                    mins = t["checkin_minutes"] + int(m["overdue_s"] // 60)
                    late.setdefault(m["public_key"], f"{m['name']} ({t['name']}) hasn't checked in for {mins} min")
        if self.alerts is not None:
            for key, message in late.items():
                self.alerts._raise("overdue", key, "warning", message)
            for a in self.store.q("SELECT subject FROM alerts WHERE kind = 'overdue' AND resolved_at IS NULL"):
                if a["subject"] not in late:
                    self.alerts._clear("overdue", a["subject"])
        return sorted(late)

    def prune(self, days: int) -> None:
        cut = time.time() - days * 86400
        self.store.x("DELETE FROM checkins WHERE at < ?", (cut,))
        self.store.x("DELETE FROM sos_alarms WHERE acked_at IS NOT NULL AND last_at < ?", (cut,))
