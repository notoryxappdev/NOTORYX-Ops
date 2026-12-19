"""Go dark: nothing transmits, nothing connects out, and the switch survives a restart."""

import asyncio
import json
import urllib.request

import pytest
from fastapi.testclient import TestClient

from notoryx_ops import alerts, godark, net, privacy
from notoryx_ops.config import Config
from notoryx_ops.radio import RadioError, RadioLink
from notoryx_ops.server import create_app
from notoryx_ops.station import Station
from notoryx_ops.store import Store


def cfg_for(tmp_path, **kw):
    return Config(path=tmp_path / "c.toml", data_dir=tmp_path, demo=True, stagger_seconds=0, **kw)


def demo(tmp_path, **kw):
    return TestClient(create_app(cfg_for(tmp_path, **kw)))


class FakeHttp:
    def __init__(self):
        self.sent = []

    def __call__(self, req, timeout):
        self.sent.append((req.full_url, json.loads(req.data)))
        return self

    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


# ---- the switch ---------------------------------------------------------------------------
def test_switch_is_saved_and_survives_a_restart(tmp_path):
    db = tmp_path / "ops.db"
    first = godark.GoDark(Store(db))
    assert not first.active and not godark.is_dark()
    view = first.set(True, "casey")
    assert view["dark"] and view["by"] == "casey" and view["since"] and godark.is_dark()

    godark._set(False)                      # the process ends...
    again = godark.GoDark(Store(db))        # ...and the station starts again
    assert again.active and godark.is_dark() and again.view()["by"] == "casey"

    again.set(False, "robin")
    godark._set(True)
    assert not godark.GoDark(Store(db)).active and not godark.is_dark()


def test_unreadable_saved_switch_counts_as_dark():
    store = Store(":memory:")
    store.x("INSERT INTO meta(key, value) VALUES ('go_dark', 'not json')")
    assert godark.GoDark(store).active and godark.is_dark()


def test_going_dark_and_live_is_audited():
    store = Store(":memory:")
    g = godark.GoDark(store)
    g.set(True, "casey")
    g.set(False, "casey")
    assert [r["action"] for r in store.q("SELECT action FROM audit ORDER BY id")] == ["go_dark", "go_live"]


def test_station_restart_stays_dark(tmp_path):
    cfg = cfg_for(tmp_path)
    with TestClient(create_app(cfg)) as c:
        assert c.get("/api/dark").json()["dark"] is False
        r = c.post("/api/dark", json={"dark": True})
        assert r.status_code == 200 and r.json()["dark"] is True
        assert c.get("/api/station").json()["dark"]["dark"] is True
    godark._set(False)
    with TestClient(create_app(cfg_for(tmp_path))) as c:   # a new process on the same data folder
        assert c.get("/api/dark").json()["dark"] is True
        assert c.post("/api/channels/send", json={"channel": "Public", "text": "hello"}).status_code == 409
        assert c.post("/api/dark", json={"dark": False}).json()["dark"] is False
        assert c.post("/api/channels/send", json={"channel": "Public", "text": "hello"}).status_code == 200


# ---- transmit -------------------------------------------------------------------------------
TRANSMITS = [
    ("POST", "/api/channels/send", {"channel": "Public", "text": "hello"}),
    ("POST", "/api/reach/who-hears-me", None),
    ("POST", "/api/reach/trace", {"path": ["a3"]}),
    ("POST", "/api/reach/route", {"public_key": "ab" * 32}),
    ("POST", "/api/fleet/poll", None),
    ("POST", "/api/fleet/1/clock-sync", None),
    ("POST", "/api/fleet/bulk/preview", {"ids": [1], "key": "flood.max", "value": "6"}),
    ("POST", "/api/fleet/bulk/apply", {"ids": [1], "key": "flood.max", "value": "6", "confirm": True}),
]


@pytest.mark.parametrize("method, path, body", TRANSMITS)
def test_dark_station_refuses_everything_that_transmits(tmp_path, method, path, body):
    with demo(tmp_path) as c:
        st = c.app.state.station
        sent = []
        st.demo.emit = lambda raw, at=None: sent.append(raw)   # anything the pretend radio puts on air
        c.post("/api/dark", json={"dark": True})
        r = c.request(method, path, json=body)
        assert r.status_code == 409 and r.json()["dark"] is True and "dark" in r.json()["detail"]
        assert sent == []


def test_field_report_is_saved_but_not_sent_while_dark(tmp_path):
    with demo(tmp_path) as c:
        c.post("/api/dark", json={"dark": True})
        body = {"kind": "tree", "lat": 44.2, "lon": -72.5, "note": "Across the road"}
        r = c.post("/api/field/reports", json={**body, "send": True, "channel": "Public"})
        assert r.status_code == 503 and "dark" in r.json()["detail"]
        assert c.post("/api/field/reports", json={**body, "send": False}).status_code == 200   # kept on the station


def test_pretend_radio_refuses_every_transmit_method_while_dark(tmp_path):
    async def run():
        st = Station(cfg_for(tmp_path))
        key = st.demo.fleet[1]["key"].hex()
        await st.radio.status(key)                     # live: answers
        st.dark.set(True, "test")
        calls = [st.radio.login(key, "x"), st.radio.status(key), st.radio.neighbours(key), st.radio.command(key, "ver"),
                 st.radio.trace(["a3"]), st.radio.path_discovery(key), st.radio.who_hears_me(0),
                 st.radio.send_channel(st.channel("Public").key, "hello")]
        for call in calls:
            with pytest.raises(RadioError, match="dark"):
                await call
        assert await st.radio.contacts() and await st.radio.channel_slots()   # reading the radio still works

    asyncio.run(run())


def test_real_radio_link_refuses_to_transmit_while_dark(tmp_path):
    class Commands:
        def __init__(self):
            self.sent = []

        async def send_chan_msg(self, idx, text):
            self.sent.append(text)
            return type("Ev", (), {"type": "ok", "payload": {}})()

        async def get_channel(self, idx):
            return type("Ev", (), {"type": "ok", "payload": {"channel_name": "Public" if idx == 0 else "",
                                                             "channel_secret": bytes([idx + 1]) * 16 if idx == 0 else b""}})()

    class Conn:
        def __init__(self):
            self.frames = []

        async def send(self, frame):
            self.frames.append(frame)

    async def run():
        link = RadioLink(Config(path=tmp_path / "c.toml", data_dir=tmp_path, radio_transport="serial"), ingest=None)
        cmds, conn = Commands(), Conn()
        link.mc = type("MC", (), {"commands": cmds, "connection_manager": conn})()
        link.state, link.self_info = "connected", {"max_channels": 2}
        key = bytes([1]) * 16
        await link.send_channel(key, "live")
        await link.share_send(b"\x01")
        godark._set(True)
        with pytest.raises(RadioError, match="dark"):
            await link.send_channel(key, "dark")
        with pytest.raises(ConnectionError, match="dark"):
            await link.share_send(b"\x02")              # an app on radio sharing can't key the radio either
        for call in (link.login("ab" * 32, "x"), link.status("ab" * 32), link.neighbours("ab" * 32),
                     link.command("ab" * 32, "ver"), link.trace(["a3"]), link.path_discovery("ab" * 32),
                     link.who_hears_me(0), link.forget_path("ab" * 32)):
            with pytest.raises(RadioError, match="dark"):
                await call
        assert cmds.sent == ["live"] and conn.frames == [b"\x01"]
        assert len(await link.channel_slots()) == 2      # receiving and reading the radio keep working

    asyncio.run(run())


def test_fleet_poller_asks_nothing_while_dark(tmp_path):
    async def run():
        st = Station(cfg_for(tmp_path))
        for n in st.demo.fleet:
            st.fleet.add(n["key"].hex(), n["name"], "demo")
        asked = []
        real = st.radio.status

        async def status(key):
            asked.append(key)
            return await real(key)

        st.radio.status = status
        st.dark.set(True, "test")
        st.fleet.poll_one = None       # a dark round must not get as far as polling one repeater
        await st.fleet.poll_round()
        assert asked == []

    asyncio.run(run())


def test_receiving_keeps_working_while_dark(tmp_path):
    with demo(tmp_path) as c:
        st = c.app.state.station
        c.post("/api/dark", json={"dark": True})
        before = st.store.one("SELECT COUNT(*) n FROM packets")["n"]
        st.demo.one()
        st.demo.emit(st.demo.sos_packet())
        assert st.store.one("SELECT COUNT(*) n FROM packets")["n"] > before
        assert len(c.get("/api/sos?open=true").json()) == 1      # the alarm still shows on the dashboard


# ---- connections out ----------------------------------------------------------------------------
def test_http_helper_refuses_while_dark(monkeypatch):
    opened = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: opened.append(a))
    net.urlopen("https://example.invalid/", timeout=1)
    godark._set(True)
    with pytest.raises(godark.DarkError):
        net.urlopen("https://example.invalid/", timeout=1)
    assert len(opened) == 1
    assert issubclass(godark.DarkError, OSError)   # callers that expect a network failure handle it as one


def test_every_network_module_goes_through_a_dark_check():
    """Each module the privacy list names either uses the guarded helper, checks the switch itself,
    or is stopped by the station when it goes dark."""
    from pathlib import Path

    import notoryx_ops

    stopped_by_station = {"mqtt_ingest", "integrations", "share", "corescope"}
    src = Path(notoryx_ops.__file__).parent
    for flow in privacy.FLOWS:
        for mod in flow.modules:
            text = (src / f"{mod}.py").read_text(encoding="utf-8")
            guarded = "from .net import urlopen" in text or "godark" in text
            assert guarded or mod in stopped_by_station, f"{mod} can reach the network while dark"


def test_dark_cuts_the_alert_channels(tmp_path, monkeypatch):
    http = FakeHttp()
    monkeypatch.setattr(alerts, "urlopen", http)
    cfg = cfg_for(tmp_path, webhook_url="https://hooks.example.invalid/ops")
    assert alerts.send(cfg, "hello", "danger", {"event": "alert"}) == {"webhook": True}
    godark._set(True)
    assert alerts.send(cfg, "hello", "danger", {"event": "alert"}) == {"webhook": False}
    assert len(http.sent) == 1


def test_sos_while_dark_shows_on_the_dashboard_and_is_sent_after_go_live(tmp_path, monkeypatch):
    http = FakeHttp()
    monkeypatch.setattr(alerts, "urlopen", http)
    with demo(tmp_path, webhook_url="https://hooks.example.invalid/ops") as c:
        st = c.app.state.station
        c.post("/api/dark", json={"dark": True})
        c.post("/api/sos/demo")
        open_now = c.get("/api/sos?open=true").json()
        assert len(open_now) == 1                                 # on screen
        row = st.store.one("SELECT * FROM alerts WHERE kind = 'sos'")
        assert row["delivered"] == 0 and http.sent == []          # not sent anywhere

        c.post("/api/dark", json={"dark": False})
        c.get("/api/dark")                                        # let the held delivery run
        for _ in range(50):
            if http.sent:
                break
            c.get("/api/dark")
        assert len(http.sent) == 1
        url, body = http.sent[0]
        assert url == "https://hooks.example.invalid/ops" and body["kind"] == "sos"
        assert "SOS from Demo Hiker" in body["message"] and "Held back while the station was dark" in body["message"]


def test_acknowledged_sos_is_not_sent_after_go_live(tmp_path, monkeypatch):
    http = FakeHttp()
    monkeypatch.setattr(alerts, "urlopen", http)
    with demo(tmp_path, webhook_url="https://hooks.example.invalid/ops") as c:
        c.post("/api/dark", json={"dark": True})
        c.post("/api/sos/demo")
        aid = c.get("/api/sos?open=true").json()[0]["id"]
        c.post(f"/api/sos/{aid}/ack", json={})
        c.post("/api/dark", json={"dark": False})
        for _ in range(5):
            c.get("/api/dark")
        assert http.sent == []


def test_dark_stops_the_flows_and_live_starts_them_again(tmp_path):
    cfg = cfg_for(tmp_path, stats_push_enabled=True, stats_push_url="https://relay.example.invalid", stats_push_token="t",
                  network_share_enabled=True, linked_enabled=True, linked_code="x" * 32, share_enabled=True, share_port=0)
    with TestClient(create_app(cfg)) as c:
        st = c.app.state.station
        assert st.stats_push._task is not None and st.linked._task is not None and st.share.server is not None
        assert st.stats_push.ready and st.net_share.on
        c.post("/api/dark", json={"dark": True})
        assert st.stats_push._task is None and st.linked._task is None and st.share.server is None
        assert not st.stats_push.ready and not st.net_share.on
        flows = c.get("/api/privacy").json()
        assert flows["dark"] is True and all(f["cut"] for f in flows["flows"])
        # Saving settings while dark must not start anything again.
        c.put("/api/settings", json={"stats_push": {"enabled": True}})
        assert st.stats_push._task is None and st.linked._task is None and st.share.server is None
        c.post("/api/dark", json={"dark": False})
        assert st.stats_push._task is not None and st.linked._task is not None and st.share.server is not None


def test_dark_station_starts_without_connecting_out(tmp_path):
    godark.GoDark(Store(cfg_for(tmp_path).db_path)).set(True, "test")
    godark._set(False)
    cfg = cfg_for(tmp_path, stats_push_enabled=True, stats_push_url="https://relay.example.invalid", stats_push_token="t",
                  linked_enabled=True, linked_code="x" * 32, share_enabled=True, share_port=0)
    with TestClient(create_app(cfg)) as c:
        st = c.app.state.station
        assert st.stats_push._task is None and st.linked._task is None and st.share.server is None


@pytest.mark.parametrize("method, path", [
    ("POST", "/api/alerts/test"), ("GET", "/api/updates"), ("POST", "/api/updates/download"),
    ("POST", "/api/integrations/stats/push"), ("POST", "/api/integrations/homeassistant/test"),
    ("POST", "/api/integrations/postgres/run"), ("POST", "/api/linked/sync"), ("POST", "/api/linked/create"),
    ("POST", "/api/maps/packs"), ("GET", "/api/public/map"), ("GET", "/api/public/stats"),
    ("POST", "/api/addons/meshtastic/send"), ("GET", "/api/addons/meshtastic/nodes/5/metadata"),
    ("POST", "/api/addons/meshtastic/nodes/5/reboot"), ("POST", "/api/addons/meshtastic/install"),
    ("POST", "/api/dms/" + "ab" * 32),
    ("POST", "/api/addons/meshtastic/dms/!a1b2c3d4"), ("POST", "/api/addons/meshtastic/dms/305419896"),
    ("POST", "/api/addons/reticulum/dms/" + "ab" * 16), ("POST", "/api/addons/reticulum/announce"),
])
def test_dark_gate_covers_every_way_out(method, path):
    assert godark.blocks(method, path)


@pytest.mark.parametrize("method, path", [
    ("GET", "/api/packets"), ("GET", "/api/nodes"), ("GET", "/api/messages"), ("GET", "/api/sos"),
    ("POST", "/api/sos/3/ack"), ("POST", "/api/dark"), ("GET", "/api/field/status"), ("PUT", "/api/settings"),
    ("POST", "/api/fleet"), ("GET", "/api/fleet"), ("GET", "/api/addons/meshtastic/messages"),
    ("GET", "/api/dms"), ("GET", "/api/dms/" + "ab" * 32), ("POST", "/api/dms/" + "ab" * 32 + "/read"),
    ("GET", "/api/addons/meshtastic/dms/!a1b2c3d4"), ("POST", "/api/addons/meshtastic/dms/!a1b2c3d4/read"),
    ("GET", "/api/addons/reticulum/dms"), ("POST", "/api/addons/reticulum/dms/" + "ab" * 16 + "/read"),
])
def test_dark_gate_leaves_looking_and_local_changes_alone(method, path):
    assert not godark.blocks(method, path)


# ---- who may switch it ------------------------------------------------------------------------
def test_only_an_admin_can_go_dark_or_live(tmp_path):
    with demo(tmp_path) as c:
        st = c.app.state.station
        for role in ("viewer", "operator", "admin"):
            st.auth.add_user(f"{role}-user", "correct horse battery", role)
        for role, want in (("viewer", 403), ("operator", 403), ("admin", 200)):
            with TestClient(c.app) as who:
                who.post("/api/auth/login", json={"username": f"{role}-user", "password": "correct horse battery"})
                assert who.get("/api/dark").status_code == 200          # everyone signed in can see the state
                assert who.post("/api/dark", json={"dark": True}).status_code == want
        assert st.dark.active and st.dark.view()["by"] == "admin-user"
        assert TestClient(c.app).post("/api/dark", json={"dark": False}).status_code == 401


def test_dark_keeps_corescope_off(tmp_path, monkeypatch):
    import asyncio

    from notoryx_ops import station as station_mod
    from notoryx_ops.config import CoreScopeSource
    from notoryx_ops.corescope import CoreScopeFeed

    async def idle(self):
        await asyncio.sleep(3600)

    monkeypatch.setattr(CoreScopeFeed, "_run", idle)  # no network: only whether it was started matters
    monkeypatch.setattr(station_mod.Station, "_corescope_feeds",
                        lambda self: [CoreScopeFeed(s, self.ingest) for s in self.cfg.corescope])
    godark._set(False)
    cfg = cfg_for(tmp_path)
    cfg.corescope = [CoreScopeSource("Test", "https://corescope.example.invalid", seed_nodes=False)]
    with TestClient(create_app(cfg)) as c:
        st = c.app.state.station
        assert st.corescope and st.corescope[0]._task is not None
        c.post("/api/dark", json={"dark": True})
        assert all(f._task is None for f in st.corescope)
        # Changing the CoreScope servers while dark must not connect.
        c.put("/api/settings", json={"corescope": [{"name": "Other", "url": "https://other.example.invalid", "seed_nodes": False}]})
        assert st.corescope and all(f._task is None for f in st.corescope)
        c.post("/api/dark", json={"dark": False})
        assert st.corescope[0]._task is not None
    godark._set(False)
