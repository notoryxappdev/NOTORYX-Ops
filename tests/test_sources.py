"""Source down versus quiet: an empty feed must say whether a source is unreachable or the mesh is quiet."""

from fastapi.testclient import TestClient

from notoryx_ops import sources
from notoryx_ops.config import Config, CoreScopeSource, MqttSource
from notoryx_ops.mqtt_ingest import observer_sign
from notoryx_ops.server import create_app
from notoryx_ops.sources import (
    CONNECTING,
    DARK,
    DOWN,
    LIVE,
    OFF,
    QUIET,
    QUIET_AFTER_S,
    observer_status,
    source_status,
    summary,
)
from notoryx_ops.station import Station

NOW = 1_800_000_000.0


def src(state, **kw):
    return source_status("mqtt", "mqtt:B", "B", state, now=NOW, **kw)


# ---- one source --------------------------------------------------------------------------------


def test_connected_with_recent_packets_is_live():
    s = src("connected", up_since=NOW - 3600, last_packet=NOW - 30)
    assert s["status"] == LIVE and s["last_healthy"] == NOW and s["down_since"] is None


def test_connected_but_nothing_heard_is_quiet_not_down():
    s = src("connected", up_since=NOW - 3600, last_packet=NOW - QUIET_AFTER_S - 60)
    assert s["status"] == QUIET
    assert s["last_healthy"] == NOW  # the source itself is fine


def test_just_connected_is_not_called_quiet_yet():
    s = src("connected", up_since=NOW - 20, last_packet=NOW - 5 * 3600)
    assert s["status"] == LIVE


def test_lost_source_is_down_with_when_it_was_last_healthy():
    s = src("disconnected", up_since=NOW - 7200, down_since=NOW - 600, last_packet=NOW - 650, error="lost")
    assert s["status"] == DOWN
    assert s["last_healthy"] == NOW - 600
    assert s["down_since"] == NOW - 600 and s["error"] == "lost"


def test_first_connect_is_connecting_but_a_failed_one_is_down():
    assert src("connecting")["status"] == CONNECTING
    failed = src("connecting", error="Connection refused", down_since=NOW - 90)
    assert failed["status"] == DOWN and failed["last_healthy"] is None  # it never got through


def test_reconnecting_after_a_drop_counts_as_down():
    s = src("connecting", up_since=NOW - 7200, down_since=NOW - 120)
    assert s["status"] == DOWN and s["last_healthy"] == NOW - 120


def test_off_and_dark():
    assert source_status("radio", "radio", "Radio", "off", now=NOW)["status"] == OFF
    assert src("stopped", dark=True)["status"] == DARK
    # The station radio keeps receiving while dark, so a lost radio is still down.
    radio = source_status("radio", "radio", "Radio", "disconnected", now=NOW, dark=True, receives_while_dark=True,
                          down_since=NOW - 60)
    assert radio["status"] == DOWN


# ---- one observer ------------------------------------------------------------------------------


def feed(status, last_healthy=NOW):
    return {"id": "mqtt:B", "name": "B", "status": status, "last_healthy": last_healthy}


def test_observer_behind_a_down_broker_is_source_down():
    o = observer_status({"last_seen": NOW - 5}, feed(DOWN, last_healthy=NOW - 300), now=NOW)
    assert o["status"] == sources.OBS_SOURCE_DOWN and o["feed_name"] == "B"
    assert o["last_healthy"] == NOW - 300  # not later than its broker went down


def test_observer_that_stopped_while_others_report_is_silent():
    o = observer_status({"last_seen": NOW - 7200}, feed(LIVE), now=NOW, others_reporting=True)
    assert o["status"] == sources.OBS_SILENT and o["last_healthy"] == NOW - 7200


def test_observer_on_a_quiet_feed_is_quiet():
    o = observer_status({"last_seen": NOW - 7200}, feed(QUIET), now=NOW, others_reporting=False)
    assert o["status"] == sources.OBS_QUIET


def test_observer_alive_without_packets_is_quiet_even_when_others_report():
    o = observer_status({"last_seen": NOW - 7200}, feed(LIVE), now=NOW, others_reporting=True, alive_at=NOW - 60)
    assert o["status"] == sources.OBS_QUIET and o["last_healthy"] == NOW - 60


def test_observer_that_said_offline_is_silent():
    o = observer_status({"last_seen": NOW - 3000}, feed(LIVE), now=NOW, alive_at=NOW - 2000, offline_at=NOW - 1900)
    assert o["status"] == sources.OBS_SILENT


def test_observer_with_recent_packet_is_live_and_unknown_feed():
    assert observer_status({"last_seen": NOW - 10}, feed(LIVE), now=NOW)["status"] == sources.OBS_LIVE
    assert observer_status({"last_seen": NOW - 9999}, None, now=NOW)["status"] == sources.OBS_UNKNOWN
    assert observer_status({"last_seen": NOW - 9999}, feed(DARK), now=NOW)["status"] == sources.OBS_DARK


# ---- the whole station -------------------------------------------------------------------------


def test_summary_tells_down_from_quiet():
    up = src("connected", up_since=NOW - 3600, last_packet=NOW - 10)
    quiet = src("connected", up_since=NOW - 3600, last_packet=NOW - 9999)
    down = {**src("disconnected", up_since=NOW - 9000, down_since=NOW - 100), "name": "Broker X"}
    off = source_status("radio", "radio", "Radio", "off", now=NOW)
    assert summary([off], now=NOW)["state"] == "none"
    s = summary([off, down], now=NOW)
    assert s["state"] == "all_down" and "Broker X" in s["text"] and "not that the mesh is quiet" in s["text"]
    assert summary([down, up], now=NOW)["state"] == "some_down"
    assert summary([quiet], now=NOW)["state"] == "quiet"
    assert summary([up, quiet], now=NOW)["state"] == "ok"
    assert summary([src("stopped", dark=True)], now=NOW, dark=True)["state"] == "dark"
    assert summary([src("connecting")], now=NOW)["state"] == "connecting"


def test_mqtt_status_messages_count_as_signs_of_life():
    key = "a1b2c3d4e5f60718"
    assert observer_sign(f"meshcore/SEA/{key}/packets", b"{}") == (key, True)
    assert observer_sign(f"meshcore/SEA/{key}/status", b'{"status": "online"}') == (key, True)
    assert observer_sign(f"meshcore/SEA/{key}/status", b'{"status": "offline"}') == (key, False)
    assert observer_sign(f"meshcore/SEA/{key}/status", b"offline") == (key, False)
    assert observer_sign("meshcore/packets", b"x") is None
    assert observer_sign("meshcore/SEA/short/packets", b"x") is None


def test_collect_reads_a_station(tmp_path):
    key = "a1b2c3d4e5f60718"
    cfg = Config(path=tmp_path / "c.toml", data_dir=tmp_path, mqtt=[MqttSource(name="Bay", host="h")],
                 corescope=[CoreScopeSource(name="Scope", url="https://scope.example")])
    st = Station(cfg)
    now = 2_000_000_000.0
    m = st.mqtt[0]
    m.state, m.connected_at, m.last_packet_at = "connected", now - 3600, now - 30
    m._sign(f"meshcore/BAY/{key}/status", b'{"status":"online"}', now - 60)
    cs = st.corescope[0]
    cs.state, cs.error, cs.connected_at, cs.down_since = "error", "timed out", now - 9000, now - 400
    st.store.touch_observer("Hill", "mqtt:Bay", now - 30, "ffff000011112222")
    st.store.touch_observer("Valley", "mqtt:Bay", now - 7200, key)          # alive, nothing to pass on
    st.store.touch_observer("Ridge", "mqtt:Bay", now - 7200, "9999888877776666")  # gone quiet alone
    st.store.touch_observer("Far", "corescope:Scope", now - 500, None)
    got = sources.collect(st, now=now)
    by = {s["id"]: s for s in got["sources"]}
    assert by["radio"]["status"] == OFF
    assert by["mqtt:Bay"]["status"] == LIVE
    assert by["corescope:Scope"]["status"] == DOWN and by["corescope:Scope"]["last_healthy"] == now - 400
    obs = {o["name"]: o["status"] for o in got["observers"]}
    assert obs == {"Hill": "live", "Valley": "quiet", "Ridge": "silent", "Far": "source_down"}
    assert got["summary"]["state"] == "some_down" and "Scope" in got["summary"]["text"]


def test_sources_route_and_observer_status(tmp_path):
    cfg = Config(path=tmp_path / "c.toml", data_dir=tmp_path, demo=True, stagger_seconds=0)
    with TestClient(create_app(cfg)) as c:
        got = c.get("/api/sources").json()
        radio = next(s for s in got["sources"] if s["id"] == "radio")
        assert radio["status"] == LIVE and radio["last_healthy"]
        assert got["summary"]["state"] == "ok"
        obs = c.get("/api/observers").json()
        assert obs and all(o["feed"] == "radio" and o["status"] in ("live", "quiet") for o in obs)


def test_still_connecting_is_named_in_an_ok_summary():
    up = src("connected", up_since=NOW - 3600, last_packet=NOW - 10)
    slow = {**src("connecting"), "name": "Slow broker"}
    s = summary([up, slow], now=NOW)
    assert s["state"] == "ok" and "Slow broker" in s["text"]


def test_mqtt_feed_that_never_connects_is_down(tmp_path):
    from notoryx_ops.ingest import Hub, Ingest
    from notoryx_ops.mqtt_ingest import MqttFeed
    from notoryx_ops.store import Store

    feed = MqttFeed(MqttSource(name="B", host="h"), Ingest(Store(tmp_path / "db.sqlite"), [], Hub()))
    feed.state = "error"
    feed._went_down("Couldn't connect to h:1883")
    s = source_status("mqtt", "mqtt:B", "B", feed.state, now=NOW, error=feed.error, up_since=feed.connected_at,
                      down_since=feed.down_since)
    assert s["status"] == DOWN and s["last_healthy"] is None and "Couldn't connect" in s["error"]
