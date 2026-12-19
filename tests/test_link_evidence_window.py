import json
import time

from notoryx_ops import analytics
from notoryx_ops.store import Store


def test_neighbour_evidence_obeys_requested_window():
    s = Store(":memory:")
    now = time.time()
    a, b = "aa" * 32, "bb" * 32
    for key in (a, b):
        s.x("INSERT INTO nodes(public_key, prefix, name, first_seen, last_seen) VALUES (?, ?, ?, ?, ?)",
            (key, key[:2], key[:2], now, now))
    s.x("INSERT INTO repeaters(public_key, name, added_at) VALUES (?, ?, ?)", (a, "A", now))
    rid = s.one("SELECT id FROM repeaters")["id"]
    neighbours = json.dumps([{"pubkey": b, "snr": 6}])
    for at, ok in ((now - 48 * 3600, 1), (now - 60, 0), (now + 60, 1)):
        s.x("INSERT INTO repeater_status(repeater_id, polled_at, ok, neighbours) VALUES (?, ?, ?, ?)",
            (rid, at, ok, neighbours))
    assert analytics.links(s, 24, now) == []
    assert len(analytics.links(s, 72, now)) == 1
    s.x("INSERT INTO repeater_status(repeater_id, polled_at, ok, neighbours) VALUES (?, ?, 1, ?)",
        (rid, now - 30, neighbours))
    assert len(analytics.links(s, 24, now)) == 1
