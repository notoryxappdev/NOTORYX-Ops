# SPDX-License-Identifier: GPL-3.0-only
"""Direct messages: every delivery state comes from a packet the radio reported."""

import time

from fake_radio import ME, RELAY_A, RELAY_B, FakeIface
from fastapi.testclient import TestClient
from notoryx_ops.config import Config
from notoryx_ops.server import create_app
from notoryx_ops.station import Station

from notoryx_ops_meshtastic import MeshtasticAddon
from notoryx_ops_meshtastic.dms import MeshtasticDms

BASE = "/api/addons/meshtastic"


def make(tmp_path):
    fake = FakeIface()
    cfg = Config(path=tmp_path / "c.toml", data_dir=tmp_path, demo=True, stagger_seconds=0)
    cfg.addons = {"meshtastic": {"transport": "serial", "stagger_s": 0, "admin_timeout_s": 2}}
    st = Station(cfg, addon_factories=[("meshtastic", lambda ctx: MeshtasticAddon(ctx, iface_factory=lambda s: fake))])
    return st, fake, TestClient(create_app(cfg, st))


def wait_connected(c):
    for _ in range(50):
        if c.get(f"{BASE}/status").json()["radio"]["state"] == "connected":
            return
        time.sleep(0.05)
    raise AssertionError("never connected")


def ack(request_id, frm, reason=None, hop_start=None, hop_limit=None):
    routing = {} if reason is None else {"errorReason": reason}
    p = {"from": frm, "to": ME, "decoded": {"portnum": "ROUTING_APP", "requestId": request_id, "routing": routing}}
    if hop_start is not None:
        p["hopStart"], p["hopLimit"] = hop_start, hop_limit
    return p


def thread(c, num):
    return c.get(f"{BASE}/dms/{num}").json()["messages"]


def test_send_relayed_then_delivered_with_round_trip(tmp_path):
    st, fake, c = make(tmp_path)
    with c:
        wait_connected(c)
        (addon,) = st.addons
        seen = []
        real = st.hub.publish
        st.hub.publish = lambda ev: (seen.append(ev), real(ev))
        r = c.post(f"{BASE}/dms/!{RELAY_A:08x}", json={"text": "  are you   up there? "})
        assert r.status_code == 200, r.text
        dm = r.json()
        assert dm["state"] == "sent" and dm["text"] == "are you up there?" and dm["peer_id"] == f"!{RELAY_A:08x}"
        sent = fake.sent_dm[-1]
        assert sent["to"] == RELAY_A and sent["want_ack"] and sent["reply_id"] is None
        assert dm["packet_id"] == sent["id"]

        # The station's own radio heard a neighbour pass it on: relayed, not delivered.
        addon.dms.on_routing(ack(sent["id"], ME))
        assert thread(c, RELAY_A)[-1]["state"] == "relayed"
        # The recipient's receipt, two hops back.
        addon.dms.on_routing(ack(sent["id"], RELAY_A, hop_start=3, hop_limit=1))
        last = thread(c, RELAY_A)[-1]
        assert last["state"] == "delivered" and last["ack_hops"] == 2 and last["trip_ms"] is not None
        # A late implicit ack never moves a delivered message backwards.
        addon.dms.on_routing(ack(sent["id"], ME))
        assert thread(c, RELAY_A)[-1]["state"] == "delivered"
        # Every change went to the dashboard as the stored row.
        states = [e["dm"]["state"] for e in seen if e["type"] == "mt_dm"]
        assert states == ["sending", "sent", "relayed", "delivered"]


def test_firmware_errors_explain_themselves_and_unknown_acks_are_ignored(tmp_path):
    st, fake, c = make(tmp_path)
    with c:
        wait_connected(c)
        (addon,) = st.addons
        assert c.post(f"{BASE}/dms/{RELAY_B}", json={"text": "hello"}).status_code == 200
        pid = fake.sent_dm[-1]["id"]
        addon.dms.on_routing(ack(999999, RELAY_B))  # not ours
        addon.dms.on_routing({"from": RELAY_B, "decoded": {}})  # not an answer to anything
        assert thread(c, RELAY_B)[-1]["state"] == "sent"
        addon.dms.on_routing(ack(pid, ME, reason="MAX_RETRANSMIT"))
        last = thread(c, RELAY_B)[-1]
        assert last["state"] == "failed" and "retries" in last["error"]
        addon.dms.on_routing(ack(pid, RELAY_B))  # too late to change the outcome
        assert thread(c, RELAY_B)[-1]["state"] == "failed"


def test_waiting_too_long_fails_or_stays_unconfirmed(tmp_path):
    st, fake, c = make(tmp_path)
    with c:
        wait_connected(c)
        (addon,) = st.addons
        quiet = c.post(f"{BASE}/dms/{RELAY_A}", json={"text": "one"}).json()
        time.sleep(3.1)  # the airtime limit between sends
        passed_on = c.post(f"{BASE}/dms/{RELAY_B}", json={"text": "two"}).json()
        addon.dms.on_routing(ack(passed_on["packet_id"], ME))
        addon.dms.give_up(quiet["id"])
        addon.dms.give_up(passed_on["id"])
        assert addon.dms.get(quiet["id"])["state"] == "failed"
        moved_on = addon.dms.get(passed_on["id"])
        assert moved_on["state"] == "unconfirmed" and "may still have arrived" in moved_on["error"]


def test_incoming_direct_messages_threads_replies_and_unread(tmp_path):
    st, fake, c = make(tmp_path)
    with c:
        wait_connected(c)
        (addon,) = st.addons
        packet = {"id": 77, "from": RELAY_A, "fromId": f"!{RELAY_A:08x}", "to": ME, "channel": 0,
                  "hopStart": 3, "hopLimit": 3, "rxSnr": 7.25, "rxRssi": -88, "decoded": {"text": "ping"}}
        channel_post = {"id": 78, "from": RELAY_B, "to": 0xFFFFFFFF, "decoded": {"text": "on the channel"}}
        for p in (packet, packet, channel_post):  # the direct one is heard twice and kept once
            addon.keep_message(p)
            addon.dms.on_text(p)
        listing = c.get(f"{BASE}/dms").json()
        assert listing["unread"] == 1 and listing["radio"]["connected"]
        (convo,) = listing["conversations"]
        assert convo["peer_num"] == RELAY_A and convo["name"] == "Ridge relay" and convo["unread"] == 1
        (got,) = thread(c, f"!{RELAY_A:08x}")
        assert got["direction"] == "in" and got["hops"] == 0 and got["snr"] == 7.25 and got["packet_id"] == 77
        # The channel message stays on the Channels page.
        assert [m["text"] for m in c.get(f"{BASE}/messages?channel=0").json()] == ["on the channel"]

        # Reply to it: the radio gets the original packet id so other apps can thread it.
        r = c.post(f"{BASE}/dms/{RELAY_A}", json={"text": "pong", "reply_to": 77})
        assert r.status_code == 200 and r.json()["reply_to"] == 77
        assert fake.sent_dm[-1]["reply_id"] == 77
        assert c.post(f"{BASE}/dms/{RELAY_A}/read").json()["ok"]
        assert c.get(f"{BASE}/dms").json()["unread"] == 0


def test_refusals(tmp_path):
    st, fake, c = make(tmp_path)
    with c:
        wait_connected(c)
        (addon,) = st.addons
        assert c.post(f"{BASE}/dms/not-a-node", json={"text": "x"}).status_code == 400
        assert c.post(f"{BASE}/dms/0", json={"text": "x"}).status_code == 400
        assert c.post(f"{BASE}/dms/{ME}", json={"text": "x"}).status_code == 400
        assert c.post(f"{BASE}/dms/{RELAY_A}", json={"text": "y" * 201}).status_code == 400
        assert c.post(f"{BASE}/dms/{RELAY_A}", json={"text": "   "}).status_code in (400, 422)
        # While the station is dark nothing goes out, the message says why, and no airtime is spent.
        addon.link.is_dark = lambda: True
        r = c.post(f"{BASE}/dms/{RELAY_A}", json={"text": "hello"})
        assert r.status_code == 503 and "dark" in r.json()["detail"]
        assert thread(c, RELAY_A)[-1]["state"] == "failed" and not fake.sent_dm
        addon.link.is_dark = lambda: False
        assert c.post(f"{BASE}/dms/{RELAY_A}", json={"text": "hello"}).status_code == 200


def test_a_restart_never_leaves_a_message_spinning(tmp_path):
    st, fake, c = make(tmp_path)
    with c:
        wait_connected(c)
        (addon,) = st.addons
        waiting = c.post(f"{BASE}/dms/{RELAY_A}", json={"text": "one"}).json()
        time.sleep(3.1)
        relayed = c.post(f"{BASE}/dms/{RELAY_B}", json={"text": "two"}).json()
        addon.dms.on_routing(ack(relayed["packet_id"], ME))
        again = MeshtasticDms(addon.store, st.hub, addon.link)
        assert again.get(waiting["id"])["state"] == "failed"
        assert again.get(relayed["id"])["state"] == "unconfirmed"
