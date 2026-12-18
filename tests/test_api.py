from fastapi.testclient import TestClient

from notoryx_ops.config import Config
from notoryx_ops.server import create_app


def make(tmp_path, **kw):
    cfg = Config(path=tmp_path / "c.toml", data_dir=tmp_path, demo=True, stagger_seconds=0, **kw)
    return TestClient(create_app(cfg))


def test_demo_station_serves_data(tmp_path):
    with make(tmp_path) as c:
        info = c.get("/api/station").json()
        assert info["demo"] is True and info["radio"]["state"] == "connected"
        assert c.get("/api/overview").json()["packets_24h"] > 100
        pk = c.get("/api/packets?limit=5").json()
        assert len(pk) == 5
        detail = c.get(f"/api/packets/{pk[0]['hash']}").json()
        assert detail["receptions"] and detail["decoded"]["payload_type"]
        assert len(c.get("/api/nodes").json()) >= 10
        assert c.get("/api/messages").json()
        assert c.get("/api/channels").json()["channels"][0]["name"] == "Public"
        assert len(c.get("/api/observers").json()) == 3
        assert len(c.get("/api/analytics/prefixes").json()) == 256
        assert c.get("/api/coverage").json()["features"]
        assert c.get("/api/replay?hours=1").status_code == 200
        assert len(c.get("/api/analytics/heatmap").json()) == 7
        fleet = c.get("/api/fleet").json()
        assert len(fleet) == 4 and all("password" not in r for r in fleet)


def test_decode_endpoint(tmp_path):
    with make(tmp_path) as c:
        assert c.post("/api/decode", json={"raw": "11017f00000000"}).json()["decoded"]["path"] == ["7f"]
        assert c.post("/api/decode", json={"raw": "zz"}).status_code == 400


def test_fleet_changes_and_bulk(tmp_path):
    with make(tmp_path) as c:
        r = c.post("/api/fleet", json={"public_key": "ab" * 32, "name": "Mine", "password": "x"})
        assert r.status_code == 200
        rid = r.json()["id"]
        assert c.post("/api/fleet", json={"public_key": "ab" * 32, "name": "Again"}).status_code == 409
        assert c.patch(f"/api/fleet/{rid}", json={"enabled": False}).json()["ok"]
        assert c.delete(f"/api/fleet/{rid}").json()["ok"]
        ids = [f["id"] for f in c.get("/api/fleet").json() if "Ridge" not in f["name"]][:2]
        prev = c.post("/api/fleet/bulk/preview", json={"ids": ids, "key": "flood.max", "value": "6"}).json()
        assert all(p.get("current") == "12" and p["changes"] for p in prev)
        assert c.post("/api/fleet/bulk/apply", json={"ids": ids, "key": "flood.max", "value": "6"}).status_code == 400
        done = c.post("/api/fleet/bulk/apply", json={"ids": ids, "key": "flood.max", "value": "6", "confirm": True}).json()
        assert all(d["ok"] for d in done)
        assert c.post("/api/fleet/bulk/preview", json={"ids": ids, "key": "name", "value": "x"}).status_code == 400


def test_admin_token_required_when_set(tmp_path):
    with make(tmp_path, admin_token="s3cret") as c:
        body = {"public_key": "cd" * 32, "name": "Mine"}
        assert c.post("/api/fleet", json=body).status_code == 401
        ok = c.post("/api/fleet", json=body, headers={"Authorization": "Bearer s3cret"})
        assert ok.status_code == 200
        assert c.get("/api/fleet").status_code == 200  # reading never needs it


def test_poll_and_alerts(tmp_path):
    with make(tmp_path) as c:
        assert c.post("/api/fleet/poll").json()["started"] is True
        assert c.post("/api/alerts/check").json()["ok"]
        alerts = c.get("/api/alerts?open=true").json()
        assert any(a["kind"] == "prefix_clash" for a in alerts)


def test_websocket_gets_live_events(tmp_path):
    with make(tmp_path) as c, c.websocket_connect("/ws") as ws:
        ev = ws.receive_json()
        assert ev["type"] in ("packet", "message", "ping", "fleet", "fleet_status", "alert")


def test_pages_are_never_served_stale(tmp_path):
    from fastapi.testclient import TestClient

    from notoryx_ops import config
    from notoryx_ops.server import create_app

    cfg = config.load(tmp_path / "config.toml")
    cfg.demo = True
    with TestClient(create_app(cfg)) as c:
        page = c.get("/settings")
        assert page.headers.get("cache-control") == "no-cache"
        assert "cache-control" not in c.get("/api/station").headers


def test_send_channel_message(tmp_path):
    from fastapi.testclient import TestClient

    from notoryx_ops import config
    from notoryx_ops.server import create_app

    cfg = config.load(tmp_path / "config.toml")
    cfg.demo = True
    with TestClient(create_app(cfg)) as c:
        r = c.post("/api/channels/send", json={"channel": "Public", "text": "hello  mesh"})
        assert r.status_code == 200, r.text
        assert c.post("/api/channels/send", json={"channel": "Public", "text": "again"}).status_code == 429
        assert c.post("/api/channels/send", json={"channel": "Public", "text": "x" * 141}).status_code == 400
        assert c.post("/api/channels/send", json={"channel": "#nope", "text": "hi"}).status_code == 404


def test_own_channel_messages_show_at_once_and_when_heard_back(tmp_path):
    from notoryx_ops.radio import RadioError

    with make(tmp_path) as c:
        st = c.app.state.station
        # The demo radio passes a sent message straight back, as a repeater would.
        r = c.post("/api/channels/send", json={"channel": "Public", "text": "radio check one"})
        assert r.status_code == 200 and r.json()["sent_id"]
        mine = [m for m in c.get("/api/messages?channel=Public&limit=300").json() if m["text"] == "radio check one"]
        assert len(mine) == 1 and mine[0]["own"] is True and not mine[0].get("pending")
        assert mine[0]["sent_id"] == r.json()["sent_id"] and mine[0]["copies"] >= 1

        # A message no repeater has passed back yet is still listed, marked as waiting.
        sid = st.store.add_sent(mine[0]["received_at"] + 1, "Public", "nobody heard this", "Demo station radio")
        rows = c.get("/api/messages?channel=Public&limit=300").json()
        waiting = [m for m in rows if m.get("pending")]
        assert [w["sent_id"] for w in waiting] == [sid] and waiting[0]["own"] and waiting[0]["hops"] is None
        assert rows == sorted(rows, key=lambda m: m["received_at"], reverse=True)
        assert not any(m.get("pending") for m in c.get("/api/messages?channel=%23other").json())

        # A send the radio refuses leaves nothing behind.
        async def refuse(key, text):
            raise RadioError("no radio")
        st.radio.send_channel = refuse
        import time
        time.sleep(3.1)  # the send route allows one message every three seconds
        assert c.post("/api/channels/send", json={"channel": "Public", "text": "lost"}).status_code == 503
        assert not st.store.q("SELECT 1 FROM sent_messages WHERE text = 'lost'")


def test_add_channel_to_station_radio(tmp_path):
    from notoryx_ops.channels import hashtag_key

    with make(tmp_path, channel_keys=["public", "#testing", "#field"]) as c:
        st = c.app.state.station
        # The demo radio holds Public and #testing. #field is known to the station only.
        state = c.get("/api/channels/radio").json()
        assert state["connected"] is True and state["free_slots"] == 6
        assert state["channels"] == {"Public": 0, "#testing": 1, "#field": None}
        r = c.post("/api/channels/send", json={"channel": "#field", "text": "hello"})
        assert r.status_code == 503 and "Add to radio" in r.json()["detail"]
        assert not st.store.q("SELECT 1 FROM sent_messages")

        r = c.post("/api/channels/radio", json={"channel": "#field"})
        assert r.status_code == 200 and r.json() == {"channel": "#field", "radio_slot": 2}
        # Asking again changes nothing.
        assert c.post("/api/channels/radio", json={"channel": "#field"}).json()["radio_slot"] == 2
        state = c.get("/api/channels/radio").json()
        assert state["channels"]["#field"] == 2 and state["free_slots"] == 5
        assert c.post("/api/channels/send", json={"channel": "#field", "text": "hello"}).status_code == 200
        assert c.post("/api/channels/radio", json={"channel": "#nope"}).status_code == 404

        # A full radio says so.
        import asyncio
        for s in asyncio.run(st.radio.channel_slots()):
            if not s["name"]:
                s.update(name="x", key=hashtag_key(f"#x{s['idx']}").hex())
        st.channels.append(type(st.channels[0])(name="#more", key=hashtag_key("#more")))
        r = c.post("/api/channels/radio", json={"channel": "#more"})
        assert r.status_code == 503 and "in use" in r.json()["detail"]
        assert c.get("/api/channels/radio").json()["free_slots"] == 0


def test_sent_message_matching(tmp_path):
    from notoryx_ops.store import Store

    s = Store(":memory:")
    a = s.add_sent(1000.0, "Public", "test", "Station")
    b = s.add_sent(1010.0, "Public", "test", "Station")
    # Someone else saying the same thing is not this station.
    assert s.match_sent("Public", "Other", "test", "h0", 1011.0) is None
    # Another channel or other words do not match either.
    assert s.match_sent("#x", "Station", "test", "h0", 1011.0) is None
    assert s.match_sent("Public", "Station", "tests", "h0", 1011.0) is None
    # The oldest waiting one is taken first, and each is matched once.
    assert s.match_sent("Public", "Station", "test", "h1", 1012.0) == a
    assert s.match_sent("Public", "Station", "test", "h2", 1013.0) == b
    assert s.match_sent("Public", "Station", "test", "h3", 1014.0) is None
    assert s.sent_for(["h1", "h2", "zz"]) == {"h1": a, "h2": b}
    # Too late to be the same message.
    c = s.add_sent(2000.0, "Public", "late", None)
    assert s.match_sent("Public", "Anyone", "late", "h4", 2000.0 + 601) is None
    assert s.waiting_sent("Public", 0) and s.waiting_sent("Public", 0)[0]["id"] == c
    assert s.waiting_sent("#x", 0) == []


def test_finds_hashtag_channel_names(tmp_path):
    import time

    from notoryx_ops import channel_names, decoder
    from notoryx_ops.channels import channel_hash, encrypt_group_text, hashtag_key

    def packet(key, text, at):
        return decoder.encode_packet(1, 0x05, [], encrypt_group_text(key, at, "Node A", text)).hex()

    assert "#hiking" in channel_names.BUILT_IN and len(set(channel_names.BUILT_IN)) == len(channel_names.BUILT_IN)
    assert channel_names.clean_name(" hikers ") == "#hikers" and channel_names.clean_name("two words") is None
    with make(tmp_path) as c:
        st = c.app.state.station
        now = int(time.time())
        private = bytes(range(16))
        for i in range(3):
            st.ingest.handle(packet(hashtag_key("#hiking"), f"built in {i}", now + i), "t", "test")
            st.ingest.handle(packet(hashtag_key("#Ridge7"), f"typed {i}", now + i), "t", "test")
            st.ingest.handle(packet(private, f"private {i}", now + i), "t", "test")
        hashes = {n: channel_hash(k) for n, k in
                  (("#hiking", hashtag_key("#hiking")), ("#Ridge7", hashtag_key("#Ridge7")), ("private", private))}
        assert len(set(hashes.values())) == 3

        # A name on the built-in list is found without asking. The others stay unnamed.
        unknown = {u["hash"]: u for u in c.get("/api/channels").json()["unknown"]}
        assert unknown[hashes["#hiking"]]["name"] == "#hiking"
        assert unknown[hashes["#Ridge7"]]["name"] is None and unknown[hashes["private"]]["name"] is None

        # A typed name is tried in a few spellings, and only counts when it authenticates a packet.
        r = c.post("/api/channels/guess", json={"names": ["nothere", "ridge8"]}).json()
        assert r["found"] == [] and r["tried"] == 2
        r = c.post("/api/channels/guess", json={"names": ["ridge7"]}).json()
        assert r["found"] == [{"hash": hashes["#Ridge7"], "name": "#Ridge7", "packets": 3}]
        unknown = {u["hash"]: u for u in c.get("/api/channels").json()["unknown"]}
        assert unknown[hashes["#Ridge7"]]["name"] == "#Ridge7" and unknown[hashes["private"]]["name"] is None

        # A name whose hash byte matches but whose key is wrong is not reported.
        finder = channel_names.NameFinder(st.store)
        clash = next(f"#x{i}" for i in range(100000) if channel_hash(hashtag_key(f"#x{i}")) == hashes["private"])
        assert finder.guess([clash], [hashes["private"]]) == []

        # Adding it moves it to the station's channels, and new messages are read.
        assert c.post("/api/channels/add", json={"channel": "two words"}).status_code == 400
        assert c.post("/api/channels/add", json={"channel": "#hiking"}).json() == {"channel": "#hiking", "added": True}
        assert c.post("/api/channels/add", json={"channel": "#hiking"}).json()["added"] is False
        data = c.get("/api/channels").json()
        assert "#hiking" in [ch["name"] for ch in data["channels"]]
        assert hashes["#hiking"] not in [u["hash"] for u in data["unknown"]]
        st.ingest.handle(packet(hashtag_key("#hiking"), "after add", now + 60), "t", "test")
        assert [m["text"] for m in c.get("/api/messages?channel=%23hiking").json()] == ["after add"]
