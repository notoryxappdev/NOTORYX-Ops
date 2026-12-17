"""SOS alarms, check-ins and the status board."""

import time

import pytest
from fastapi.testclient import TestClient

from notoryx_ops import fieldmsg
from notoryx_ops.alerts import Alerts
from notoryx_ops.auth import ENDPOINT_ROLES
from notoryx_ops.config import Config
from notoryx_ops.emergency import REPEAT_WINDOW_S, Emergency
from notoryx_ops.field import Field
from notoryx_ops.ingest import Hub
from notoryx_ops.server import create_app
from notoryx_ops.store import Store

SOS = "[NOTORYX SOS] Need help | 2026-05-02 14:05 UTC | Pos 44.26012,-72.57501 | Battery 62%"


class Recorder:
    """Stands in for Alerts: keeps what would have gone to the alert channels."""

    def __init__(self):
        self.raised, self.updates, self.resolved = [], [], []

    def sos_raise(self, alarm_id, message):
        self.raised.append((alarm_id, message))

    def sos_update(self, alarm_id, message):
        self.updates.append((alarm_id, message))

    def sos_resolve(self, alarm_id):
        self.resolved.append(alarm_id)


def make():
    store = Store(":memory:")
    rec = Recorder()
    return Emergency(store, None, rec, Field(store)), store, rec


# ---- the message formats ----------------------------------------------------------------
def test_parse_sos_with_phone_position():
    p = fieldmsg.parse(SOS)
    assert p["kind"] == "sos" and p["status"] == "sos" and p["label"] == "Need help"
    assert (p["lat"], p["lon"]) == (44.26012, -72.57501) and not p["position_stale"]
    assert p["battery"] == 62 and p["stamp"] == "2026-05-02 14:05"
    assert time.gmtime(p["sent_at"])[:5] == (2026, 5, 2, 14, 5)


def test_parse_sos_with_radio_advert_position_and_without_one():
    p = fieldmsg.parse("[NOTORYX SOS] Need help | 2026-05-02 14:05 UTC | Radio advert 44.2601,-72.5750 (may be stale) | Battery 9%")
    assert (p["lat"], p["lon"]) == (44.2601, -72.575) and p["position_stale"] and p["battery"] == 9
    p = fieldmsg.parse("[NOTORYX SOS] Need help | 2026-05-02 14:05 UTC | No position")
    assert p["kind"] == "sos" and p["lat"] is None and p["no_position"]


def test_parse_all_clear_and_the_older_tag():
    assert fieldmsg.parse("[NOTORYX SOS] All clear | 2026-05-02 14:40 UTC")["kind"] == "all_clear"
    assert fieldmsg.parse("  [Bastion SOS] Need help | 2026-05-02 14:05 UTC | No position")["kind"] == "sos"
    assert fieldmsg.parse("[Bastion Check-in] Delayed | 2026-05-02 14:05 UTC")["status"] == "delayed"


@pytest.mark.parametrize("words, status", [
    ("I'm OK", "ok"), ("At Camp", "camp"), ("At camp", "camp"), ("Delayed", "delayed"),
    ("Heading Back", "returning"), ("Heading back", "returning"), ("Fishing", "other"),
])
def test_parse_check_in_statuses_from_both_apps(words, status):
    p = fieldmsg.parse(f"[NOTORYX Check-in] {words} | 2026-05-02 13:00 UTC | Pos 44.26012,-72.57501 | Battery 80%")
    assert p["kind"] == "checkin" and p["status"] == status and p["label"] == words and p["battery"] == 80


def test_parse_open_check_in_text_copy():
    p = fieldmsg.parse("CHECK-IN: I'm safe. Back by six [fs:1a2b]")
    assert p["status"] == "ok" and p["note"] == "Back by six" and p["twin_id"] == "1a2b"
    assert fieldmsg.parse("CHECK-IN: Need help. [fs:00ff]")["status"] == "help"
    p = fieldmsg.parse("CHECK-IN: On my way. | 44.260120,-72.575010 [fs:00ff]")
    assert p["status"] == "moving" and (p["lat"], p["lon"]) == (44.26012, -72.57501)
    assert fieldmsg.parse("CHECK-IN: At the meeting point. [fs:0a0a]")["status"] == "arrived"
    assert fieldmsg.parse("CHECK-IN: I'm safe. [fs:0000]") is None      # id 0 is never sent
    assert fieldmsg.parse("CHECK-IN: Gone fishing. [fs:1a2b]") is None  # not one of the four statuses
    assert fieldmsg.parse("CHECK-IN: I'm safe.") is None                # no id: not this format


@pytest.mark.parametrize("text", [
    "", "checking in", "SOS", "anyone seen my [NOTORYX SOS] sticker?", "⚑ flood 44.2,-72.5 Water",
    "[NOTORYX SOS]x" * 0,
])
def test_ordinary_text_is_not_a_check_in(text):
    assert fieldmsg.parse(text) is None


def test_bad_fields_are_dropped_not_fatal():
    p = fieldmsg.parse("[NOTORYX SOS] Need help | not a time | Pos 95.0,-72.5 | Battery 250% | Pos 0.0,0.0")
    assert p["kind"] == "sos" and p["lat"] is None and p["battery"] is None and p["stamp"] is None


# ---- alarms: dedupe ---------------------------------------------------------------------
def test_repeats_from_one_sender_update_the_same_alarm():
    em, _store, rec = make()
    now = time.time()
    assert em.on_text("Public", "Rowan", "[NOTORYX SOS] Need help | 2026-05-02 14:05 UTC | No position", now) == "sos"
    em.on_text("Public", "Rowan", "[NOTORYX SOS] Need help | 2026-05-02 14:10 UTC | Pos 44.26012,-72.57501 | Battery 60%", now + 300)
    em.on_text("Public", "rowan", "[NOTORYX SOS] Need help | 2026-05-02 14:15 UTC | Pos 44.27000,-72.58000 | Battery 58%", now + 600)
    alarms = em.alarms()
    assert len(alarms) == 1
    a = alarms[0]
    assert a["count"] == 3 and a["open"] and a["first_at"] == now and a["last_at"] == now + 600
    assert (a["lat"], a["lon"]) == (44.27, -72.58) and a["battery"] == 58   # the latest position and battery win
    assert len(rec.raised) == 1                             # one message to the alert channels, not three
    assert len(rec.updates) == 1 and "now has a position" in rec.updates[0][1]


def test_one_message_heard_twice_counts_once():
    em, _store, rec = make()
    now = time.time()
    em.on_text("Public", "Rowan", SOS, now)
    em.on_text("direct", "Rowan", SOS, now + 2)   # the direct copy of the same send
    assert em.alarms()[0]["count"] == 1 and len(rec.raised) == 1


def test_two_senders_get_two_alarms():
    em, _store, rec = make()
    em.on_text("Public", "Rowan", SOS)
    em.on_text("Public", "Sage", SOS)
    assert {a["sender"] for a in em.alarms(open_only=True)} == {"Rowan", "Sage"} and len(rec.raised) == 2


def test_need_help_check_in_raises_an_alarm_too():
    em, _store, _rec = make()
    assert em.on_text("family", "Rowan", "CHECK-IN: Need help. Twisted ankle [fs:1a2b]") == "checkin"
    a = em.alarms(open_only=True)
    assert len(a) == 1 and a[0]["kind"] == "help"
    em.on_text("family", "Rowan", SOS)   # an SOS from the same person joins it and makes it an SOS
    a = em.alarms(open_only=True)
    assert len(a) == 1 and a[0]["kind"] == "sos" and a[0]["count"] == 2


def test_ordinary_check_in_raises_nothing():
    em, _store, rec = make()
    assert em.on_text("Public", "Rowan", "[NOTORYX Check-in] I'm OK | 2026-05-02 13:00 UTC") == "checkin"
    assert em.on_text("Public", "Rowan", "hello there") is None
    assert em.alarms() == [] and rec.raised == []


# ---- alarms: acknowledgement ------------------------------------------------------------
def test_acknowledgement_is_kept_with_who_and_when():
    em, store, rec = make()
    em.on_text("Public", "Rowan", SOS)
    aid = em.alarms(open_only=True)[0]["id"]
    before = time.time()
    a = em.acknowledge(aid, "casey", "  On the radio   with them ")
    assert a["acked_by"] == "casey" and a["acked_at"] >= before and a["ack_note"] == "On the radio with them"
    assert not a["open"] and em.alarms(open_only=True) == []
    assert rec.resolved == [aid]
    # The first acknowledgement stands.
    again = em.acknowledge(aid, "someone else")
    assert again["acked_by"] == "casey" and rec.resolved == [aid]
    assert em.acknowledge(999, "casey") is None
    audit = store.q("SELECT action, detail FROM audit WHERE action = 'sos_acknowledge'")
    assert len(audit) == 1 and "casey" in audit[0]["detail"]


def test_repeats_after_acknowledgement_stay_quiet_but_a_later_sos_is_new():
    em, _store, rec = make()
    now = time.time()
    em.on_text("Public", "Rowan", "[NOTORYX SOS] Need help | 2026-05-02 14:05 UTC | No position", now)
    aid = em.alarms()[0]["id"]
    em.acknowledge(aid, "casey")
    em.on_text("Public", "Rowan", "[NOTORYX SOS] Need help | 2026-05-02 14:10 UTC | No position", now + 300)
    assert em.alarms(open_only=True) == [] and em.alarms()[0]["count"] == 2 and len(rec.raised) == 1
    later = now + 300 + REPEAT_WINDOW_S + 1
    em.on_text("Public", "Rowan", "[NOTORYX SOS] Need help | 2026-05-02 16:00 UTC | No position", later)
    open_now = em.alarms(open_only=True)
    assert len(open_now) == 1 and open_now[0]["id"] != aid and len(rec.raised) == 2


def test_all_clear_marks_the_alarm_but_an_operator_still_acknowledges():
    em, _store, rec = make()
    now = time.time()
    em.on_text("Public", "Rowan", SOS, now)
    assert em.on_text("Public", "Rowan", "[NOTORYX SOS] All clear | 2026-05-02 14:40 UTC", now + 900) == "all_clear"
    a = em.alarms(open_only=True)
    assert len(a) == 1 and a[0]["all_clear_at"] == now + 900
    assert "All clear" in rec.updates[-1][1]
    # A fresh SOS reopens the same alarm.
    em.on_text("Public", "Rowan", "[NOTORYX SOS] Need help | 2026-05-02 14:50 UTC | No position", now + 1500)
    a = em.alarms(open_only=True)
    assert len(a) == 1 and a[0]["all_clear_at"] is None and "SOS again" in rec.updates[-1][1]


def test_sos_after_an_acknowledged_all_clear_is_a_new_alarm():
    em, _store, rec = make()
    now = time.time()
    em.on_text("Public", "Rowan", "[NOTORYX SOS] Need help | 2026-05-02 14:05 UTC | No position", now)
    aid = em.alarms()[0]["id"]
    em.acknowledge(aid, "casey")
    em.on_text("Public", "Rowan", "[NOTORYX SOS] All clear | 2026-05-02 14:10 UTC", now + 300)
    # A late copy of the first SOS changes nothing.
    em.on_text("#team", "Rowan", "[NOTORYX SOS] Need help | 2026-05-02 14:05 UTC | No position", now + 320)
    assert em.alarms(open_only=True) == [] and len(rec.raised) == 1
    # Help asked for again, well inside the repeat window, must not stay quiet.
    em.on_text("Public", "Rowan", "[NOTORYX SOS] Need help | 2026-05-02 14:20 UTC | No position", now + 900)
    open_now = em.alarms(open_only=True)
    assert len(open_now) == 1 and open_now[0]["id"] != aid and len(rec.raised) == 2


def test_all_clear_with_no_alarm_is_only_a_check_in():
    em, _store, _rec = make()
    em.on_text("Public", "Rowan", "[NOTORYX SOS] All clear | 2026-05-02 14:40 UTC")
    assert em.alarms() == []
    assert em.board()["others"][0]["status"] == "clear"


def test_sos_position_joins_the_track():
    em, _store, _rec = make()
    em.on_text("Public", "Rowan", SOS)
    tracks = em.field.tracks(1)
    assert len(tracks) == 1 and tracks[0]["name"] == "Rowan" and tracks[0]["points"][0][:2] == [-72.57501, 44.26012]


def test_sos_goes_to_the_alert_list_even_from_an_ignored_node(tmp_path):
    store = Store(":memory:")
    key = "ab" * 32
    store.upsert_node(key, "Rowan", "companion", None, None, 1, time.time(), None)
    store.ignore(key, "Rowan")
    em = Emergency(store, Hub(), Alerts(Config(path=tmp_path / "c.toml", data_dir=tmp_path), store, Hub()), Field(store))
    em.on_text("Public", "Rowan", SOS)
    rows = store.q("SELECT * FROM alerts WHERE kind = 'sos'")
    assert len(rows) == 1 and rows[0]["severity"] == "danger" and "SOS from Rowan" in rows[0]["message"]
    assert rows[0]["resolved_at"] is None
    em.acknowledge(em.alarms()[0]["id"], "casey")
    assert store.one("SELECT resolved_at FROM alerts WHERE kind = 'sos'")["resolved_at"] is not None


# ---- status board and overdue -------------------------------------------------------------
def team_of(store, em, names):
    field = em.field
    team = field.add_team("North crew")
    members = []
    for i, name in enumerate(names):
        key = f"{i + 1:02x}" * 32
        store.upsert_node(key, name, "companion", None, None, 1, time.time(), None)
        members.append({"public_key": key})
    field.set_members(team["id"], members)
    return team["id"]


def test_board_shows_each_members_latest_check_in():
    em, store, _rec = make()
    tid = team_of(store, em, ["Rowan", "Sage", "Quinn"])
    now = time.time()
    em.on_text("team-north-crew", "Rowan", "[NOTORYX Check-in] At camp | 2026-05-02 12:00 UTC", now - 3000)
    em.on_text("team-north-crew", "Rowan", "[NOTORYX Check-in] Heading back | 2026-05-02 13:00 UTC | Battery 70%", now - 600)
    em.on_text("team-north-crew", "Sage", "[NOTORYX Check-in] Delayed | 2026-05-02 13:05 UTC", now - 300)
    em.on_text("Public", "Passer By", "[NOTORYX Check-in] I'm OK | 2026-05-02 13:05 UTC", now - 100)
    b = em.board(now)
    team = b["teams"][0]
    assert team["id"] == tid and team["checkin_minutes"] == 0 and team["overdue"] == 0
    by = {m["name"]: m for m in team["members"]}
    assert by["Rowan"]["status"] == "returning" and by["Rowan"]["label"] == "Heading back" and by["Rowan"]["battery"] == 70
    assert by["Rowan"]["at"] == now - 600
    assert by["Sage"]["status"] == "delayed"
    assert by["Quinn"]["status"] is None and by["Quinn"]["at"] is None
    assert [o["name"] for o in b["others"]] == ["Passer By"]


def test_overdue_after_the_interval_and_not_before():
    em, store, _rec = make()
    tid = team_of(store, em, ["Rowan", "Sage"])
    start = time.time()
    em.set_watch(tid, 60)
    store.x("UPDATE team_watch SET since = ?", (start,))
    em.on_text("t", "Rowan", "[NOTORYX Check-in] I'm OK | 2026-05-02 13:00 UTC", start + 10 * 60)

    def late(at):
        return {m["name"]: m["overdue"] for m in em.board(at)["teams"][0]["members"]}

    # Nobody is overdue the moment the interval is set, even with no check-in at all.
    assert late(start + 1) == {"Rowan": False, "Sage": False}
    assert late(start + 59 * 60) == {"Rowan": False, "Sage": False}
    # Sage never checked in: overdue an hour after the interval was set. Rowan: an hour after the check-in.
    assert late(start + 61 * 60) == {"Rowan": False, "Sage": True}
    assert late(start + 71 * 60) == {"Rowan": True, "Sage": True}
    b = em.board(start + 71 * 60)["teams"][0]
    assert b["overdue"] == 2 and b["members"][0]["overdue_s"] is not None
    # A new check-in clears it.
    em.on_text("t", "Sage", "[NOTORYX Check-in] Delayed | 2026-05-02 14:20 UTC", start + 70 * 60)
    assert late(start + 71 * 60) == {"Rowan": True, "Sage": False}


def test_interval_off_means_nobody_is_overdue_and_bad_values_are_refused():
    em, store, _rec = make()
    tid = team_of(store, em, ["Rowan"])
    em.set_watch(tid, 30)
    store.x("UPDATE team_watch SET since = ?", (time.time() - 7200,))
    assert em.board()["teams"][0]["overdue"] == 1
    em.set_watch(tid, 0)
    assert em.board()["teams"][0]["overdue"] == 0
    with pytest.raises(ValueError):
        em.set_watch(tid, 7)
    with pytest.raises(ValueError):
        em.set_watch(999, 60)


def test_someone_who_needs_help_sorts_first_and_is_flagged():
    em, store, _rec = make()
    team_of(store, em, ["Rowan", "Sage"])
    now = time.time()
    em.on_text("t", "Rowan", "[NOTORYX Check-in] I'm OK | 2026-05-02 13:00 UTC", now - 60)
    em.on_text("t", "Sage", SOS, now - 30)
    team = em.board(now)["teams"][0]
    assert team["urgent"] == 1 and team["members"][0]["name"] == "Sage" and team["members"][0]["status"] == "sos"


def test_overdue_members_raise_and_clear_an_alert(tmp_path):
    store = Store(":memory:")
    alerts = Alerts(Config(path=tmp_path / "c.toml", data_dir=tmp_path), store, Hub())
    em = Emergency(store, None, alerts, Field(store))
    tid = team_of(store, em, ["Rowan"])
    em.set_watch(tid, 15)
    store.x("UPDATE team_watch SET since = ?", (time.time() - 3600,))
    assert em.check_overdue() == ["01" * 32]
    a = store.q("SELECT * FROM alerts WHERE kind = 'overdue' AND resolved_at IS NULL")
    assert len(a) == 1 and "Rowan (North crew) hasn't checked in" in a[0]["message"]
    em.check_overdue()
    assert len(store.q("SELECT * FROM alerts WHERE kind = 'overdue'")) == 1   # not raised twice
    em.on_text("t", "Rowan", "[NOTORYX Check-in] I'm OK | 2026-05-02 13:00 UTC")
    assert em.check_overdue() == []
    assert store.q("SELECT * FROM alerts WHERE kind = 'overdue' AND resolved_at IS NULL") == []


def test_direct_message_matches_a_member_by_key_prefix():
    em, store, _rec = make()
    team_of(store, em, ["Rowan"])
    em.on_text("direct", None, "[NOTORYX Check-in] At camp | 2026-05-02 13:00 UTC", sender_key=("01" * 32)[:12])
    assert em.board()["teams"][0]["members"][0]["status"] == "camp"


# ---- through the API, in demo mode ----------------------------------------------------------
def demo(tmp_path, **kw):
    cfg = Config(path=tmp_path / "c.toml", data_dir=tmp_path, demo=True, stagger_seconds=0, **kw)
    return TestClient(create_app(cfg))


def test_demo_has_a_status_board_and_an_alarm_history(tmp_path):
    with demo(tmp_path) as c:
        board = c.get("/api/field/status").json()
        team = board["teams"][0]
        assert team["name"] == "Demo Search Team" and team["checkin_minutes"] == 60 and team["overdue"] >= 1
        assert {m["status"] for m in team["members"]} >= {"camp", "returning", "delayed", "ok"}
        assert any(o["status"] == "moving" for o in board["others"])
        history = c.get("/api/sos").json()
        assert len(history) == 1 and history[0]["acked_by"] == "demo operator" and not history[0]["open"]
        assert c.get("/api/sos?open=true").json() == []


def test_demo_sos_arrives_as_a_real_packet_and_is_acknowledged(tmp_path):
    with demo(tmp_path) as c:
        st = c.app.state.station
        q = st.hub.subscribe()
        assert c.post("/api/sos/demo").json() == {"ok": True, "sender": "Demo Hiker"}
        events = []
        while not q.empty():
            events.append(q.get_nowait())
        assert any(e["type"] == "sos" and e["event"] == "new" for e in events)   # what makes every dashboard alarm
        open_now = c.get("/api/sos?open=true").json()
        assert len(open_now) == 1
        a = open_now[0]
        assert a["sender"] == "Demo Hiker" and a["lat"] is not None and a["battery"] == 41 and a["channel"] == "Public"
        assert c.post("/api/sos/demo").status_code == 200    # the repeat joins it
        assert len(c.get("/api/sos?open=true").json()) == 1
        r = c.post(f"/api/sos/{a['id']}/ack", json={"note": "Team sent"})
        assert r.status_code == 200 and r.json()["acked_by"] == "station" and r.json()["ack_note"] == "Team sent"
        assert c.get("/api/sos?open=true").json() == []
        assert c.post(f"/api/sos/{a['id']}/ack", json={}).status_code == 409
        assert c.post("/api/sos/999/ack", json={}).status_code == 404
        member = next(m for m in c.get("/api/field/status").json()["teams"][0]["members"] if m["name"] == "Demo Hiker")
        assert member["status"] == "sos" and member["urgent"]
        # The next demo SOS comes from someone else, so the alarm shows again.
        assert c.post("/api/sos/demo").json()["sender"] == "Demo Truck"
        assert [x["sender"] for x in c.get("/api/sos?open=true").json()] == ["Demo Truck"]
        assert c.post("/api/sos/demo?all_clear=true").json()["sender"] == "Demo Truck"
        assert c.get("/api/sos?open=true").json()[0]["all_clear_at"] is not None


def test_check_in_interval_endpoint(tmp_path):
    with demo(tmp_path) as c:
        tid = c.get("/api/field/status").json()["teams"][0]["id"]
        assert c.put(f"/api/field/teams/{tid}/checkin", json={"minutes": 0}).json()["minutes"] == 0
        assert c.get("/api/field/status").json()["teams"][0]["overdue"] == 0
        assert c.put(f"/api/field/teams/{tid}/checkin", json={"minutes": 7}).status_code == 400
        assert c.put(f"/api/field/teams/{tid}/checkin", json={"minutes": 120}).json()["minutes"] == 120


def test_roles_match_the_table_in_auth(tmp_path):
    """Every SOS, status board and go dark endpoint asks for exactly the role auth.ENDPOINT_ROLES names."""
    rank = {"viewer": 0, "operator": 1, "admin": 2}
    with demo(tmp_path) as c:
        st = c.app.state.station
        declared = {(m, r.path) for r in c.app.routes for m in getattr(r, "methods", ())}
        assert set(ENDPOINT_ROLES) <= declared
        for role in rank:
            st.auth.add_user(f"{role}-user", "correct horse battery", role)
        assert c.get("/api/field/status").status_code == 401   # accounts are on now: sign in first
        team = st.store.one("SELECT id FROM teams")["id"]
        for role in rank:
            with TestClient(c.app) as who:
                assert who.post("/api/auth/login", json={"username": f"{role}-user", "password": "correct horse battery"}).status_code == 200
                for (method, path), need in ENDPOINT_ROLES.items():
                    url = path.replace("{alarm_id}", "999").replace("{tid}", str(team))
                    body = {"dark": False} if path == "/api/dark" else {"minutes": 60} if path.endswith("/checkin") else {}
                    r = who.request(method, url, json=None if method == "GET" else body)
                    if rank[role] < rank[need]:
                        assert r.status_code == 403, (role, method, path, r.status_code)
                    else:
                        assert r.status_code != 403 and r.status_code != 401, (role, method, path, r.status_code)
