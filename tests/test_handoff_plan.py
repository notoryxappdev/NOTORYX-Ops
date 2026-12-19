from notoryx_ops.failover import standby


def test_handoff_rank_and_uncovered():
    now = 10000
    def station(id, keys):
        return {"id": id, "station": id, "me": id == "main", "received_at": now, "sent_at": now,
                "repeaters": [{"key": k, "checked_at": now, "poll_ok": True} for k in keys]}
    s = standby([station("main", "abcd"), station("small", "a"), station("large", "ab")], now, 7200)
    plan = s["scenarios"][0]
    assert [(c["id"], c["covered"]) for c in plan["candidates"]] == [("large", 2), ("small", 1)]
    assert plan["lost_keys"] == ["c", "d"]
    assert plan["retained"] == 2
