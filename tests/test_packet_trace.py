"""Packet lookups behind the Live map's packet detail panel and node popup."""

import time

from fastapi.testclient import TestClient

from notoryx_ops.config import Config
from notoryx_ops.server import create_app
from notoryx_ops.store import Store

KEY_A = "a1" + "11" * 31
KEY_B = "a1" + "22" * 31  # shares the one-byte hash with KEY_A
KEY_C = "c3" + "33" * 31


def make(tmp_path, **kw):
    cfg = Config(path=tmp_path / "c.toml", data_dir=tmp_path, demo=True, stagger_seconds=0, **kw)
    return TestClient(create_app(cfg))


def row(h, t, path, ptype="group_text", node_key=None, src=None, snr=5.0, observer="Station"):
    return {"hash": h, "received_at": t, "observer": observer, "source": "radio", "route": "flood",
            "ptype": ptype, "hops": len(path), "hash_size": 1, "path": path, "snr": snr, "rssi": -90.0,
            "raw": "00", "channel_hash": "d1" if ptype == "group_text" else None, "src_hash": src,
            "dest_hash": None, "node_key": node_key, "summary": f"packet {h}"}


def test_node_packets_from_and_through():
    s = Store(":memory:")
    now = time.time()
    s.add_packet(row("h1", now - 50, ["c3", "a1"]))                       # through A (or B)
    s.add_packet(row("h1", now - 49, ["c3", "a1", "7f"], snr=-2.0))       # a second copy of the same packet
    s.add_packet(row("h2", now - 40, [], ptype="advert", node_key=KEY_A))  # A's own advert
    s.add_packet(row("h3", now - 30, ["c3"], ptype="text", src="a1"))      # sent by A (or B)
    s.add_packet(row("h4", now - 20, ["c3"]))                              # nothing to do with A
    s.add_packet(row("h5", now - 10, ["a1b2"]))                            # a longer hash that isn't A's
    s.add_packet(row("h6", now - 5, ["a111"]))                             # a longer hash that is A's
    s.add_packet(row("h7", now - 90000, ["a1"]))                           # too old

    got = s.node_packets(KEY_A, now - 3600)
    assert [(r["hash"], r["role"], r["copies"]) for r in got] == [
        ("h6", "through", 1), ("h3", "from", 1), ("h2", "from", 1), ("h1", "through", 2)]
    assert got[-1]["path"] == ["c3", "a1", "7f"]  # the newest copy stands for the packet
    assert [r["hash"] for r in s.node_packets(KEY_A, now - 3600, limit=2)] == ["h6", "h3"]
    assert [r["hash"] for r in s.node_packets(KEY_C, now - 3600)] == ["h4", "h3", "h1"]


def test_node_packets_leave_out_ignored_senders():
    s = Store(":memory:")
    now = time.time()
    s.add_packet(row("h1", now - 5, ["c3"], ptype="advert", node_key=KEY_A))
    assert [r["hash"] for r in s.node_packets(KEY_C, now - 60)] == ["h1"]
    s.ignore(KEY_A)
    assert s.node_packets(KEY_C, now - 60) == []


def test_recent_packets_by_hash():
    s = Store(":memory:")
    now = time.time()
    s.add_packet(row("h1", now - 3, ["c3"]))
    s.add_packet(row("h2", now - 2, ["c3"]))
    s.add_packet(row("h1", now - 1, ["c3", "a1"]))
    assert [r["path"] for r in s.recent_packets(phash="h1")] == [["c3", "a1"], ["c3"]]
    assert s.recent_packets(phash="nope") == []


def test_packet_api_for_the_live_map(tmp_path):
    with make(tmp_path) as c:
        pk = c.get("/api/packets?limit=200").json()
        one = pk[0]
        same = c.get(f"/api/packets?hash={one['hash']}").json()
        assert same and all(r["hash"] == one["hash"] for r in same)

        detail = c.get(f"/api/packets/{one['hash']}").json()
        assert {"decoded", "message", "receptions", "channel_name", "channel_verified"} <= set(detail)
        assert len(detail["receptions"]) == len(same)
        for r in detail["receptions"]:  # what the detail panel shows for each copy heard
            assert {"received_at", "observer", "path", "hops", "snr", "rssi", "route"} <= set(r)

        chat = next(p for p in pk if p["ptype"] == "group_text" and "encrypted" not in p["summary"])
        d = c.get(f"/api/packets/{chat['hash']}").json()
        assert d["channel_verified"] is True and d["channel_name"] == d["message"]["channel"]

        node = c.get("/api/nodes").json()[0]
        got = c.get(f"/api/nodes/{node['public_key']}/packets?limit=5").json()
        assert got["prefix"] == node["public_key"][:2] and got["shares_prefix_with"] >= 0
        assert len(got["packets"]) <= 5
        for r in got["packets"]:
            assert r["role"] in ("from", "through") and r["copies"] >= 1 and isinstance(r["path"], list)
        assert c.get("/api/nodes/xyz/packets").status_code == 400
