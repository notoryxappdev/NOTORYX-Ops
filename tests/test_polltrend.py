from notoryx_ops.polltrend import WINDOW, poll_trend


def samples(now, prior, recent):
    return ([{"polled_at": now-WINDOW-100-i, "ok": ok} for i, ok in enumerate(prior)]
            + [{"polled_at": now-100-i, "ok": ok} for i, ok in enumerate(recent)])


def test_degradation_and_recovery():
    now = 200000
    assert poll_trend(samples(now, [1]*10, [1]*6+[0]*4), now)["degrading"]
    assert poll_trend(samples(now, [1]*10, [1]*9+[0]), now)["recovered"]
    assert not poll_trend(samples(now, [0]*10, [0]*10), now)["degrading"]


def test_insufficient_or_future_not_evidence():
    now = 200000
    rows = samples(now, [1]*5, [0]*4) + [{"polled_at": now+1, "ok": False}]
    assert poll_trend(rows, now) is None
