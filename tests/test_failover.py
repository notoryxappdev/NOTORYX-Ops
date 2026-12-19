from notoryx_ops.failover import standby


def test_standby_excludes_stale_failed_and_watch_only():
    now = 10000
    def rep(key, **kwargs):
        return {"key": key, "checked_at": now - 1, "poll_ok": True, **kwargs}
    def station(id, reps, sent=now):
        return {"id": id, "station": id, "me": id == "me", "sent_at": sent,
                "received_at": now, "repeaters": reps}
    result = standby([
        station("me", [rep("a"), rep("b"), rep("c", poll_ok=False)]),
        station("backup", [rep("a"), rep("b", watch_only=True), rep("c", checked_at=now+1)]),
        station("stale", [rep("b")], sent=0),
    ], now, 7200)
    assert result["targets"] == 3
    assert result["verified"] == 2
    assert result["unknown"] == 1
    assert [s["lost"] for s in result["scenarios"]] == [1, 0, 0]
    assert result["scenarios"][0]["retained"] == 1


def test_no_stations():
    assert standby([], 10000, 7200)["verified"] == 0
