import asyncio
import json
import time
from datetime import datetime, timezone

import pytest

from notoryx_ops import config, decoder, settings
from notoryx_ops.config import CoreScopeSource
from notoryx_ops.corescope import CoreScopeFeed, normalize_url, parse_observation, with_path, ws_url
from notoryx_ops.ingest import Hub, Ingest
from notoryx_ops.store import Store

KEY = "ab" * 32
OBS_KEY = "cd" * 32


def iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def advert_raw(path: list[bytes] | None = None) -> bytes:
    app = decoder.encode_advert_app_data(2, "Hilltop", 41.9, -87.6)
    payload = bytes.fromhex(KEY) + (1_700_000_000).to_bytes(4, "little") + bytes(64) + app
    return decoder.encode_packet(1, 0x04, path or [], payload)


def feed(tmp_path, fetch=None, connect=None):
    store = Store(tmp_path / "ops.db")
    ingest = Ingest(store, [], Hub())
    return CoreScopeFeed(CoreScopeSource(name="Test", url="https://cs.example.org"), ingest, fetch=fetch, connect=connect)


def live(raw: bytes, path: list[str], observer="Roof Observer", t=None, direction="rx", key=OBS_KEY):
    return {"type": "packet", "data": {
        "raw_hex": raw.hex().upper(), "path_json": json.dumps(path), "observer_id": key.upper(),
        "observer_name": observer, "snr": "7.5", "rssi": "-98", "direction": direction,
        "observed_at": iso(t or time.time())}}


@pytest.mark.parametrize("given,want", [
    ("corescope.example.org", "https://corescope.example.org"),
    ("https://analyzer.example.org/live#/live", "https://analyzer.example.org"),
    ("https://example.org/corescope/", "https://example.org/corescope"),
    ("http://10.0.0.4:3000/api", "http://10.0.0.4:3000"),
])
def test_normalize_url(given, want):
    assert normalize_url(given) == want


def test_normalize_url_rejects_junk():
    with pytest.raises(ValueError):
        normalize_url("")
    with pytest.raises(ValueError):
        normalize_url("ftp://x")


def test_ws_url():
    assert ws_url("https://a.org") == "wss://a.org/ws"
    assert ws_url("http://a.org:80/x") == "ws://a.org:80/x/ws"


def test_with_path_puts_the_observers_path_back():
    raw = advert_raw()
    out = decoder.decode(with_path(raw, ["0bf586", "cd1308"]))
    assert out.path == ["0bf586", "cd1308"] and out.hash_size == 3
    assert out.packet_hash == decoder.decode(raw).packet_hash  # the path isn't part of the hash
    assert out.advert and out.advert.public_key == KEY
    back = decoder.decode(with_path(with_path(raw, ["0bf586"]), []))
    assert back.path == [] and back.payload == decoder.decode(raw).payload


def test_with_path_keeps_raw_for_bad_paths_and_traces():
    raw = advert_raw([b"\x01"])
    assert with_path(raw, ["01", "0203"]) == raw  # mixed sizes
    assert with_path(raw, ["zz"]) == raw
    assert with_path(raw, None) == raw
    trace = decoder.encode_packet(2, 0x09, [b"\x10"], bytes(9) + b"\xaa")
    assert with_path(trace, ["aa", "bb"]) == trace


def test_parse_observation_skips_transmissions_and_empty():
    assert parse_observation(live(advert_raw(), [], direction="tx")["data"]) is None
    assert parse_observation({"raw_hex": ""}) is None
    o = parse_observation(live(advert_raw(), ["aa"])["data"])
    assert o["observer_key"] == OBS_KEY and o["snr"] == 7.5 and o["rssi"] == -98


def test_live_packets_are_stored_once_per_observer_and_path(tmp_path):
    f = feed(tmp_path)
    raw = advert_raw()
    f.on_message(json.dumps(live(raw, ["aa"])))
    f.on_message(json.dumps(live(raw, ["aa"])))          # the same observation again
    f.on_message(json.dumps(live(raw, ["aa", "bb"])))    # same observer, another path: kept
    f.on_message(json.dumps(live(raw, ["aa"], observer="Other", key="12" * 32)))
    rows = f.store.q("SELECT observer, path, source FROM packets ORDER BY id")
    assert [(r["observer"], json.loads(r["path"])) for r in rows] == [
        ("Roof Observer", ["aa"]), ("Roof Observer", ["aa", "bb"]), ("Other", ["aa"])]
    assert rows[0]["source"] == "corescope:Test"
    assert f.messages == 4 and f.skipped == 1
    node = f.store.one("SELECT * FROM nodes WHERE public_key = ?", (KEY,))
    assert node["name"] == "Hilltop" and node["adverts"] >= 1


def test_mqtt_copy_of_the_same_observation_is_skipped(tmp_path):
    f = feed(tmp_path)
    raw = with_path(advert_raw(), ["aa"])
    # The broker delivered it first, under the name the station knows that observer by.
    f.ingest.handle(raw, "Roof (mqtt)", "mqtt:home", 7.5, -98, observer_key=OBS_KEY, dedupe=True)
    f.on_message(json.dumps(live(advert_raw(), ["aa"])))
    assert f.store.one("SELECT COUNT(*) n FROM packets")["n"] == 1
    assert f.skipped == 1


def test_garbage_messages_are_ignored(tmp_path):
    f = feed(tmp_path)
    for m in ("not json", json.dumps({"type": "stats"}), json.dumps({"type": "packet", "data": "x"}),
              json.dumps({"type": "packet", "data": {"raw_hex": "zz"}})):
        f.on_message(m)
    assert f.store.one("SELECT COUNT(*) n FROM packets")["n"] == 0


async def test_backfill_fetches_missed_observations_oldest_first(tmp_path):
    now = time.time()
    asked = []

    def fetch(path, timeout):
        asked.append(path)
        return {"packets": [
            {"raw_hex": advert_raw().hex(), "observations": [
                {"direction": "rx", "observer_id": "b1" * 32, "observer_name": "B", "path_json": '["bb"]', "timestamp": iso(now - 60)},
                {"direction": "rx", "observer_id": OBS_KEY, "observer_name": "A", "path_json": '["aa"]', "timestamp": iso(now - 120)},
                {"direction": "rx", "observer_id": "0d" * 32, "observer_name": "Old", "path_json": "[]", "timestamp": iso(now - 7200)},
            ]},
        ]}

    f = feed(tmp_path, fetch=fetch)
    assert await f.backfill() == 2
    assert "since=" in asked[0] and "expand=observations" in asked[0]
    rows = f.store.q("SELECT observer, received_at FROM packets ORDER BY id")
    assert [r["observer"] for r in rows] == ["A", "B"]  # oldest first, the 2 h old one left out
    assert abs(rows[0]["received_at"] - (now - 120)) < 2
    assert await f.backfill() == 0  # a second catch-up finds them stored


async def test_seed_nodes_adds_new_and_keeps_known(tmp_path):
    pages = [
        {"nodes": [{"public_key": KEY, "name": "Their name", "role": "repeater", "lat": 1, "lon": 2,
                    "last_seen": iso(time.time() - 30)},
                   {"public_key": "ef" * 32, "name": "Far", "role": "companion", "lat": 41.1, "lon": -88.2,
                    "last_seen": iso(time.time() - 600)},
                   {"public_key": "12" * 32, "name": "Nowhere", "role": "repeater", "lat": 0, "lon": 0},
                   {"public_key": "short", "name": "bad"}],
         "has_more": False},
    ]

    def fetch(path, timeout):
        assert path.startswith("/api/nodes?limit=")
        return pages.pop(0)

    f = feed(tmp_path, fetch=fetch)
    f.store.upsert_node(KEY, "Our name", "repeater", 41.9, -87.6, 0, time.time() - 3600, None)
    assert await f.seed_nodes() == 2
    assert f.store.one("SELECT lat FROM nodes WHERE public_key = ?", ("12" * 32,))["lat"] is None
    ours = f.store.one("SELECT * FROM nodes WHERE public_key = ?", (KEY,))
    assert ours["name"] == "Our name" and ours["lat"] == 41.9  # our own advert wins
    assert ours["last_seen"] > time.time() - 60                 # but "last seen" moves forward
    far = f.store.one("SELECT * FROM nodes WHERE public_key = ?", ("ef" * 32,))
    assert far["node_type"] == "companion" and far["adverts"] == 0 and far["lat"] == 41.1
    assert f.store.get_meta("corescope_seed:https://cs.example.org")


async def test_run_connects_catches_up_and_reads_the_feed(tmp_path):
    msgs = [json.dumps(live(advert_raw(), ["aa"]))]
    done = asyncio.Event()

    class WS:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            done.set()

        def __aiter__(self):
            return self

        async def __anext__(self):
            if msgs:
                return msgs.pop(0)
            raise StopAsyncIteration

    f = feed(tmp_path, fetch=lambda p, t: {"packets": []}, connect=lambda: WS())
    f.start()
    await asyncio.wait_for(done.wait(), 5)
    f.stop()
    assert f.messages == 1 and f.connected_at
    assert f.store.one("SELECT COUNT(*) n FROM packets")["n"] == 1


def test_settings_round_trip_and_validation(tmp_path):
    cfg = config.load(tmp_path / "config.toml")
    settings.apply_changes(cfg, {"corescope": [{"url": "analyzer.example.org/live#/live", "seed_nodes": False}]})
    settings.save(cfg)
    again = config.load(tmp_path / "config.toml")
    assert again.corescope == [CoreScopeSource(name="analyzer.example.org", url="https://analyzer.example.org", seed_nodes=False)]
    view = settings.public_view(again)
    assert view["corescope"][0]["url"] == "https://analyzer.example.org" and view["corescope_known"]
    with pytest.raises(ValueError):
        settings.apply_changes(cfg, {"corescope": [{"url": "https://a.org"}, {"url": "a.org/live", "name": "Other"}]})
    with pytest.raises(ValueError):
        settings.apply_changes(cfg, {"corescope": [{"url": ""}]})


async def test_list_only_nodes_raise_no_prefix_clash(tmp_path):
    from notoryx_ops.alerts import Alerts

    f = feed(tmp_path, fetch=lambda p, t: {"nodes": [
        {"public_key": "77" + "01" * 31, "name": "R1", "role": "repeater", "last_seen": iso(time.time())},
        {"public_key": "77" + "02" * 31, "name": "R2", "role": "repeater", "last_seen": iso(time.time())},
    ], "has_more": False})
    await f.seed_nodes()
    alerts = Alerts(config.Config(path=tmp_path / "c.toml", data_dir=tmp_path), f.store, Hub())
    alerts.check_prefix_clashes(time.time())
    assert not f.store.q("SELECT * FROM alerts WHERE kind = 'prefix_clash'")
