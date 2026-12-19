"""NOAA/NWS weather radar overlay: off by default, US only, listed as an outgoing connection when on."""

import urllib.error

import pytest
from fastapi.testclient import TestClient

from notoryx_ops import godark, privacy, weather
from notoryx_ops.config import Config
from notoryx_ops.server import create_app

PNG = b"\x89PNG\r\n\x1a\nfake"
# z=6 squares: one over Kansas, one over Germany.
KANSAS = (6, 14, 24)
GERMANY = (6, 33, 21)


def test_coverage_is_us_only():
    assert weather.covered(*KANSAS)
    assert not weather.covered(*GERMANY)
    assert weather.covered(5, 1, 7)      # Alaska
    assert weather.covered(7, 7, 56)     # Hawaii


def test_tile_url_is_the_square_in_web_mercator():
    url = weather.tile_url(0, 0, 0)
    assert url.startswith(weather.UPSTREAM)
    assert "bbox=-20037508.34,-20037508.34,20037508.34,20037508.34" in url and "bboxSR=3857" in url


def test_off_by_default_and_refuses_tiles():
    assert Config(path=__import__("pathlib").Path("x.toml")).weather_radar is False
    calls = []
    r = weather.Radar(lambda: False, fetch=lambda u: calls.append(u) or PNG)
    with pytest.raises(weather.RadarOff):
        r.tile(*KANSAS)
    assert calls == [] and r.info()["status"] == "off"


def test_outside_coverage_never_asks_noaa():
    calls = []
    r = weather.Radar(lambda: True, fetch=lambda u: calls.append(u) or PNG)
    assert r.tile(*GERMANY) is None
    assert r.tile(14, 0, 0) is None  # past the zoom range
    assert calls == []


def test_tiles_are_cached_briefly():
    t = [1000.0]
    calls = []
    r = weather.Radar(lambda: True, fetch=lambda u: calls.append(u) or PNG, clock=lambda: t[0])
    assert r.tile(*KANSAS) == PNG
    assert r.tile(*KANSAS) == PNG and len(calls) == 1
    t[0] += weather.TTL_S + 1
    r.tile(*KANSAS)
    assert len(calls) == 2
    assert r.info()["status"] == "live"


def test_unreachable_noaa_is_reported_as_down():
    def boom(_url):
        raise urllib.error.URLError("no route")

    r = weather.Radar(lambda: True, fetch=boom)
    assert r.info()["status"] == "idle"
    with pytest.raises(weather.RadarUnreachable):
        r.tile(*KANSAS)
    info = r.info()
    assert info["status"] == "down" and "no route" in info["last_error"]


def test_not_an_image_is_refused():
    r = weather.Radar(lambda: True, fetch=lambda u: b"<html>error</html>")
    with pytest.raises(weather.RadarUnreachable):
        r.tile(*KANSAS)


def test_dark_station_fetches_nothing():
    godark._set(True)
    r = weather.Radar(lambda: True)  # the real fetch: it must stop at the dark check, before any network
    with pytest.raises(weather.RadarUnreachable):
        r.tile(*KANSAS)


def test_flow_is_listed_and_follows_the_setting(tmp_path):
    flow = next(f for f in privacy.FLOWS if f.id == "weather_radar")
    assert not flow.radio_data and "weather" in flow.modules
    cfg = Config(path=tmp_path / "c.toml", data_dir=tmp_path, demo=True, stagger_seconds=0)
    calls = []
    import notoryx_ops.station as station_mod

    with TestClient(create_app(cfg, station_mod.Station(cfg, radar_fetch=lambda u: calls.append(u) or PNG))) as c:
        flows = {f["id"]: f for f in c.get("/api/privacy").json()["flows"]}
        assert flows["weather_radar"]["on"] is False
        assert c.get("/maps/weather/radar/6/14/24.png").status_code == 404
        info = c.get("/api/weather").json()
        assert info["enabled"] is False and "US only" in info["coverage"] and "Not a warning service" in info["not_a_warning"]

        assert c.put("/api/settings", json={"integrations": {"weather_radar": True}}).status_code == 200
        assert {f["id"]: f for f in c.get("/api/privacy").json()["flows"]}["weather_radar"]["on"] is True
        got = c.get("/maps/weather/radar/6/14/24.png")
        assert got.status_code == 200 and got.content == PNG
        assert c.get("/maps/weather/radar/6/33/21.png").status_code == 204  # Germany: nothing asked
        assert len(calls) == 1
        assert c.get("/api/weather").json()["status"] == "live"
