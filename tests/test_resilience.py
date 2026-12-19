from notoryx_ops.netgraph import resilience


def test_resilience_counts_unique_exposed_and_ignores_unknown():
    r = resilience({"obs:west", "a", "b", "c", "unknown"},
                   {"a": ["b", "c", "unknown"], "b": ["c"]}, {"a", "b", "c", "unheard"})
    assert r == {"score": 33, "observed": 3, "exposed": 2, "worst_loss": 2}


def test_no_evidence_is_not_perfect():
    assert resilience({"obs:a"}, {}, {"a"})["score"] is None
    assert resilience({"a"}, {}, {"a"})["score"] == 100
