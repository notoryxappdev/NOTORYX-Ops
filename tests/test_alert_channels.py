import json

import pytest
from fastapi.testclient import TestClient

from notoryx_ops import alerts, config, privacy, settings
from notoryx_ops.server import create_app


class FakeHttp:
    """Stands in for urlopen: records each request and answers 200 (or fails)."""

    def __init__(self, fail: tuple[str, ...] = ()):
        self.sent: list[tuple[str, dict, dict]] = []
        self.fail = fail

    def __call__(self, req, timeout):
        self.sent.append((req.full_url, dict(req.header_items()), json.loads(req.data)))
        if any(f in req.full_url for f in self.fail):
            raise OSError("down")
        return self

    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def cfg_with(tmp_path, **kw):
    cfg = config.load(tmp_path / "config.toml")
    for k, v in kw.items():
        setattr(cfg, k, v)
    return cfg


@pytest.mark.parametrize("url, parts", [
    ("https://ntfy.sh/ops-alerts", ("https://ntfy.sh", "ops-alerts")),
    ("https://push.example.org/ntfy/Hill_Top-1/", ("https://push.example.org/ntfy", "Hill_Top-1")),
])
def test_ntfy_topic_url_is_split_into_server_and_topic(url, parts):
    assert alerts.ntfy_parts(url) == parts


@pytest.mark.parametrize("url", ["https://ntfy.sh", "https://ntfy.sh/", "https://ntfy.sh/bad topic", "ntfy.sh/topic"])
def test_ntfy_url_without_a_topic_is_refused(url):
    with pytest.raises(ValueError):
        alerts.ntfy_parts(url)


def test_ntfy_alert_is_published_as_json_with_priority_and_token(tmp_path, monkeypatch):
    http = FakeHttp()
    monkeypatch.setattr(alerts, "urlopen", http)
    cfg = cfg_with(tmp_path, name="Gipfel Süd ⛰", ntfy_url="https://ntfy.sh/ops-alerts", ntfy_token="tk_abc")
    assert alerts.send(cfg, "Hilltop battery 3.4 V", "danger", {}) == {"ntfy": True}
    url, headers, body = http.sent[0]
    assert url == "https://ntfy.sh"
    assert body == {"topic": "ops-alerts", "title": "Gipfel Süd ⛰", "message": "Hilltop battery 3.4 V",
                    "priority": 4, "tags": ["red_circle"]}
    assert headers["Authorization"] == "Bearer tk_abc"


def test_ntfy_without_token_sends_no_authorization(tmp_path, monkeypatch):
    http = FakeHttp()
    monkeypatch.setattr(alerts, "urlopen", http)
    alerts.send(cfg_with(tmp_path, ntfy_url="https://ntfy.sh/ops-alerts"), "quiet", "info", {})
    assert "Authorization" not in http.sent[0][1] and http.sent[0][2]["priority"] == 2


def test_every_channel_gets_the_alert_and_reports_on_its_own(tmp_path, monkeypatch):
    http = FakeHttp(fail=("hook.example",))
    monkeypatch.setattr(alerts, "urlopen", http)
    cfg = cfg_with(tmp_path, discord_webhook="https://discord.example/api/webhooks/1/x",
                   ntfy_url="https://ntfy.sh/ops-alerts", webhook_url="https://hook.example/in")
    assert alerts.channels(cfg) == ["discord", "ntfy", "webhook"]
    sent = alerts.send(cfg, "Hilltop is quiet", "warning", {"event": "alert"})
    assert sent == {"discord": True, "ntfy": True, "webhook": False}
    assert [u for u, _, _ in http.sent] == ["https://discord.example/api/webhooks/1/x", "https://ntfy.sh",
                                             "https://hook.example/in"]


def test_ntfy_settings_round_trip_and_stay_secret(tmp_path):
    cfg = cfg_with(tmp_path)
    settings.apply_changes(cfg, {"alerts": {"ntfy_url": "https://ntfy.sh/ops-alerts", "ntfy_token": "tk_abc"}})
    settings.save(cfg)
    again = config.load(cfg.path)
    assert again.ntfy_url == "https://ntfy.sh/ops-alerts" and again.ntfy_token == "tk_abc"
    view = settings.public_view(again)
    assert view["alerts"]["ntfy_url_set"] and view["alerts"]["ntfy_token_set"]
    assert "ops-alerts" not in str(view) and "tk_abc" not in str(view)
    settings.apply_changes(again, {"alerts": {"ntfy_url": None, "ntfy_token": None}})  # untouched fields keep their value
    assert again.ntfy_url == "https://ntfy.sh/ops-alerts"


@pytest.mark.parametrize("bad", ["https://ntfy.sh/", "ftp://ntfy.sh/topic", "https://ntfy.sh/two words"])
def test_bad_ntfy_url_is_refused_in_settings(tmp_path, bad):
    cfg = cfg_with(tmp_path)
    with pytest.raises(ValueError):
        settings.apply_changes(cfg, {"alerts": {"ntfy_url": bad}})
    assert cfg.ntfy_url == ""


def test_ntfy_turns_the_alerts_flow_on(tmp_path):
    flow = next(f for f in privacy.FLOWS if f.id == "alerts")
    assert not flow.on(cfg_with(tmp_path))
    assert flow.on(cfg_with(tmp_path, ntfy_url="https://ntfy.sh/ops-alerts"))


def test_test_alert_route_uses_every_channel(tmp_path, monkeypatch):
    http = FakeHttp()
    monkeypatch.setattr(alerts, "urlopen", http)
    cfg = cfg_with(tmp_path, demo=True, ntfy_url="https://ntfy.sh/ops-alerts", webhook_url="https://hook.example/in")
    with TestClient(create_app(cfg)) as c:
        r = c.post("/api/alerts/test")
    assert r.status_code == 200 and r.json() == {"ntfy": True, "webhook": True}
    assert http.sent[0][2]["tags"] == ["white_check_mark"] and http.sent[1][2]["event"] == "test"


def test_test_alert_route_needs_a_channel(tmp_path):
    with TestClient(create_app(cfg_with(tmp_path, demo=True))) as c:
        r = c.post("/api/alerts/test")
    assert r.status_code == 400 and "ntfy" in r.json()["detail"]


@pytest.mark.parametrize("fail, delivered", [((), 1), (("hook.example",), 0)])
def test_alert_counts_as_delivered_only_when_every_channel_took_it(tmp_path, monkeypatch, fail, delivered):
    import asyncio

    from notoryx_ops.ingest import Hub
    from notoryx_ops.store import Store

    http = FakeHttp(fail=fail)
    monkeypatch.setattr(alerts, "urlopen", http)
    cfg = cfg_with(tmp_path, ntfy_url="https://ntfy.sh/ops-alerts", webhook_url="https://hook.example/in")
    store = Store(tmp_path / "t.sqlite")
    aid = store.raise_alert("battery", "ab" * 32, "warning", "Hilltop battery low")
    asyncio.run(alerts.Alerts(cfg, store, Hub()).deliver(aid))
    assert store.one("SELECT delivered FROM alerts WHERE id = ?", (aid,))["delivered"] == delivered
    assert http.sent[1][2]["kind"] == "battery" and http.sent[0][2]["priority"] == 3
