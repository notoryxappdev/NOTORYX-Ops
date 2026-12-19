"""The station side of the Reticulum add-on, with a stand-in for the worker process."""

import time
from contextlib import contextmanager

from fastapi.testclient import TestClient
from notoryx_ops.config import Config
from notoryx_ops.server import create_app
from notoryx_ops.station import Station

from notoryx_ops_reticulum import ReticulumAddon

BASE = "/api/addons/reticulum"
ME = "aa" * 16
PEER = "0123456789abcdef0123456789abcdef"


class FakeRunner:
    """Records what the station asks the worker for; the test plays the worker's answers."""

    def __init__(self, on_event):
        self.on_event = on_event
        self.commands = []
        self.running = False
        self.starts = 0

    async def start(self, first):
        self.running = True
        self.starts += 1
        self.commands.append(first)

    async def send(self, cmd):
        if not self.running:
            raise RuntimeError("Reticulum isn't running.")
        self.commands.append(cmd)

    async def stop(self):
        if self.running:
            self.running = False
            self.commands.append({"op": "stop"})

    def ops(self):
        return [c["op"] for c in self.commands]


def make(tmp_path, **settings):
    cfg = Config(path=tmp_path / "c.toml", data_dir=tmp_path, demo=True, stagger_seconds=0)
    cfg.addons = {"reticulum": settings}
    holder = {}

    def factory(ctx):
        holder["addon"] = ReticulumAddon(ctx, runner_factory=lambda cb: holder.setdefault("runner", FakeRunner(cb)))
        return holder["addon"]

    st = Station(cfg, addon_factories=[("reticulum", factory)])
    return st, holder, TestClient(create_app(cfg, st))


def until(check, what="condition"):
    for _ in range(100):
        if check():
            return
        time.sleep(0.02)
    raise AssertionError(f"never saw {what}")


def play(c, addon, ev):
    """Hand the station one line from the worker, on the station's own event loop."""
    c.portal.call(lambda: _sync(addon, ev))


async def _sync(addon, ev):
    addon._on_event(ev)


@contextmanager
def running(tmp_path):
    st, h, c = make(tmp_path, enabled=True)
    with c:
        until(lambda: h["runner"].starts == 1, "the worker start")
        play(c, h["addon"], {"ev": "ready", "address": ME, "name": "Base"})
        until(lambda: "announce" in h["runner"].ops(), "the first announce")
        yield st, h["addon"], h["runner"], c


def test_off_until_an_admin_turns_it_on_then_starts_and_announces(tmp_path):
    st, h, c = make(tmp_path)
    with c:
        assert c.get(f"{BASE}/status").json()["state"] == "off"
        assert h["runner"].starts == 0
        flow = [f for f in c.get("/api/privacy").json()["flows"] if f["id"] == "addon:reticulum:lxmf"][0]
        assert flow["on"] is False and flow["radio_data"] is True

        r = c.put(f"{BASE}/settings", json={"enabled": True, "name": "  Ridge   base ", "tcp": ["rns.example.net:4242"]})
        assert r.status_code == 200, r.text
        start = h["runner"].commands[0]
        assert start["op"] == "start" and start["name"] == "Ridge base"
        assert start["interfaces"] == {"local": True, "tcp": ["rns.example.net:4242"]}
        assert start["configdir"].startswith(str(tmp_path))
        play(c, h["addon"], {"ev": "ready", "address": ME, "name": "Ridge base"})
        until(lambda: "announce" in h["runner"].ops(), "an announce")
        s = c.get(f"{BASE}/status").json()
        assert s["state"] == "running" and s["address"] == ME
        assert [f for f in c.get("/api/privacy").json()["flows"] if f["id"] == "addon:reticulum:lxmf"][0]["on"]
        assert st.cfg.addons["reticulum"]["enabled"] is True


def test_settings_refuse_bad_hubs_and_need_an_admin(tmp_path):
    st, h, c = make(tmp_path)
    with c:
        r = c.put(f"{BASE}/settings", json={"tcp": ["not a hub"]})
        assert r.status_code == 400 and "host:port" in r.json()["detail"]
        assert c.put(f"{BASE}/settings", json={"tcp": ["hub.example:70000"]}).status_code == 400
        c.post("/api/auth/setup", json={"username": "boss", "password": "long enough pw"})
        st.auth.add_user("op", "correct horse battery", "operator")
        c.cookies.clear()
        assert c.put(f"{BASE}/settings", json={"enabled": True}).status_code == 401
        c.post("/api/auth/login", json={"username": "op", "password": "correct horse battery"})
        assert c.put(f"{BASE}/settings", json={"enabled": True}).status_code == 403
        assert st.cfg.addons["reticulum"]["enabled"] is False


def test_send_then_delivery_proof(tmp_path):
    with running(tmp_path) as (st, addon, runner, c):
        seen = []
        real = st.hub.publish
        st.hub.publish = lambda ev: (seen.append(ev), real(ev))
        r = c.post(f"{BASE}/dms/{PEER.upper()}", json={"text": "  water at the hut?  "})
        assert r.status_code == 200, r.text
        dm = r.json()
        assert dm["state"] == "sending" and dm["text"] == "water at the hut?" and dm["peer"] == PEER
        assert runner.commands[-1] == {"op": "send", "id": str(dm["id"]), "dest": PEER, "text": "water at the hut?"}
        for state in ("finding_path", "sent", "delivered"):
            play(c, addon, {"ev": "delivery", "id": str(dm["id"]), "state": state})
        # A late, stray report changes nothing once delivered.
        play(c, addon, {"ev": "delivery", "id": str(dm["id"]), "state": "failed", "reason": "late"})
        (msg,) = c.get(f"{BASE}/dms/{PEER}").json()["messages"]
        assert msg["state"] == "delivered" and msg["delivered_at"] and msg["error"] is None
        assert [e["dm"]["state"] for e in seen if e.get("type") == "rn_dm"] == ["sending", "finding_path", "sent", "delivered"]


def test_failure_reason_and_refusals(tmp_path):
    with running(tmp_path) as (st, addon, runner, c):
        dm = c.post(f"{BASE}/dms/{PEER}", json={"text": "hello"}).json()
        play(c, addon, {"ev": "delivery", "id": str(dm["id"]), "state": "failed", "reason": "No path to that address."})
        assert addon.get(dm["id"])["state"] == "failed" and addon.get(dm["id"])["error"] == "No path to that address."

        assert c.post(f"{BASE}/dms/xyz", json={"text": "hi"}).status_code == 400
        assert c.post(f"{BASE}/dms/{ME}", json={"text": "hi"}).status_code == 400
        assert c.post(f"{BASE}/dms/{PEER}", json={"text": "   "}).status_code == 400
        assert c.post(f"{BASE}/dms/{PEER}", json={"text": "x" * 2001}).status_code == 400


def test_incoming_messages_peers_dedupe_and_unread(tmp_path):
    with running(tmp_path) as (st, addon, runner, c):
        play(c, addon, {"ev": "peer", "hash": PEER, "name": "Hiker", "hops": 2})
        msg = {"ev": "message", "hash": "ff" * 32, "from": PEER, "name": "", "text": "on the ridge", "ts": 1, "rssi": None, "snr": None}
        play(c, addon, msg)
        play(c, addon, msg)  # delivered twice: kept once
        play(c, addon, {**msg, "hash": "ee" * 32, "from": "not-hex"})
        d = c.get(f"{BASE}/dms").json()
        assert d["unread"] == 1
        (conv,) = d["conversations"]
        assert conv["peer"] == PEER and conv["name"] == "Hiker" and conv["last_text"] == "on the ridge"
        assert c.get(f"{BASE}/peers").json()[0]["hops"] == 2
        c.post(f"{BASE}/dms/{PEER}/read")
        assert c.get(f"{BASE}/dms").json()["unread"] == 0


def test_go_dark_stops_reticulum_and_go_live_starts_it(tmp_path):
    with running(tmp_path) as (st, addon, runner, c):
        dm = c.post(f"{BASE}/dms/{PEER}", json={"text": "still going?"}).json()
        assert c.post("/api/dark", json={"dark": True}).json()["dark"] is True
        assert runner.running is False and addon.state == "dark"
        assert addon.get(dm["id"])["state"] == "failed"
        # The station's own Go dark gate answers first; the add-on refuses too.
        assert c.post(f"{BASE}/dms/{PEER}", json={"text": "hi"}).status_code == 409
        assert c.post(f"{BASE}/announce").status_code == 409
        flow = [f for f in c.get("/api/privacy").json()["flows"] if f["id"] == "addon:reticulum:lxmf"][0]
        assert flow["cut"] is True
        c.post("/api/dark", json={"dark": False})
        until(lambda: runner.starts == 2, "a restart on Go live")


def test_worker_that_dies_marks_waiting_messages_failed(tmp_path):
    with running(tmp_path) as (st, addon, runner, c):
        dm = c.post(f"{BASE}/dms/{PEER}", json={"text": "hello"}).json()
        runner.running = False
        play(c, addon, {"ev": "exit", "code": 1})
        assert addon.state == "stopped" and "unexpectedly" in addon.error
        assert addon.get(dm["id"])["state"] == "failed"
        assert c.post(f"{BASE}/dms/{PEER}", json={"text": "again"}).status_code == 503


def test_messages_waiting_at_restart_become_failed(tmp_path):
    st, h, c = make(tmp_path)
    with c:
        pass
    # As if the station had been switched off while a message was on its way.
    st.store.x("INSERT INTO rn_dms(at, peer, direction, text, state, read) VALUES (1, ?, 'out', 'x', 'sent', 1)", (PEER,))
    st2, h2, c2 = make(tmp_path)
    with c2:
        (m,) = h2["addon"].thread(PEER)
        assert m["state"] == "failed" and "restarted" in m["error"]


def test_worker_config_only_has_the_interfaces_asked_for():
    from notoryx_ops_reticulum.worker import config_text

    text = config_text({"local": False, "tcp": ["hub.example.net:4242"]})
    assert "share_instance = No" in text and "enable_transport = False" in text
    assert "AutoInterface" not in text
    assert "target_host = hub.example.net" in text and "target_port = 4242" in text
    assert "AutoInterface" in config_text({"local": True, "tcp": []})
    assert "TCPClientInterface" not in config_text({"local": True, "tcp": []})
