import json
import time

from notoryx_ops import netgraph
from notoryx_ops.store import Store


def test_outage_multiple_nodes_and_observers():
    s = Store(":memory:")
    now = time.time()
    a, b, c = ("aa" * 32, "bb" * 32, "cc" * 32)
    for key in (a, b, c):
        s.x("INSERT INTO nodes(public_key, prefix, name, first_seen, last_seen) VALUES (?, ?, ?, ?, ?)",
            (key, key[:2], key[:2], now, now))
    for observer, path in (("West", ["cc", "bb", "aa"]), ("East", ["aa", "bb", "cc"])):
        s.x("INSERT INTO packets(hash, received_at, observer, source, route, ptype, hops, hash_size, path, raw)"
            " VALUES (?, ?, ?, 'radio', 'flood', 'text', 3, 1, ?, '00')",
            (observer, now, observer, json.dumps(path)))
    baseline = netgraph.outage(s, [], now=now)
    assert baseline["reachable_before"] == baseline["reachable_after"] == 3
    assert netgraph.outage(s, [a], now=now)["additional_unreachable"] == 0
    result = netgraph.outage(s, [a, c, "missing"], now=now)
    assert result["reachable_after"] == 0
    assert result["selected_reachable_nodes"] == 2
    assert result["additional_unreachable"] == 1
    assert result["unknown_count"] == 1
    assert result["unreachable"][0]["id"] == b
    assert netgraph.outage(s, ["obs:East", "obs:West"], now=now)["additional_unreachable"] == 3
    assert netgraph.outage(s, [], now=now) == baseline
