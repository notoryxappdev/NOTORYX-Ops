"""NOAA/NWS weather radar for the live map. Off until an admin turns it on.

The station fetches the radar images and hands them to the dashboard, the same way it does
base map tiles, so the browser never talks to NOAA itself and the connection shows in the
Station page's "What leaves this station" list. What's sent: the map squares you look at,
which says roughly which area you are viewing. Nothing the radios heard is sent.

Limits, shown on the map too:
  * US coverage only (the lower 48, Alaska, Hawaii, Puerto Rico and Guam). Map squares
    outside it are never requested.
  * Base reflectivity: where the radars see precipitation a few minutes ago. It is not a
    warning service and says nothing about watches or warnings. Use NWS alerts for those.
"""

from __future__ import annotations

import math
import threading
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

from .net import urlopen

UPSTREAM = ("https://mapservices.weather.noaa.gov/eventdriven/rest/services/radar/radar_base_reflectivity/MapServer/export")
HOST = "mapservices.weather.noaa.gov"
USER_AGENT = "NOTORYX-Ops weather radar"
ATTRIBUTION = "Radar: NOAA/NWS"
TTL_S = 120              # radar images change every few minutes; refetch after two
MAX_TILES = 400          # kept in memory, about 10 MB
MIN_ZOOM, MAX_ZOOM = 2, 10  # past 10 the radar has no more detail; the map stretches the last image
COVERAGE = "US only (lower 48, Alaska, Hawaii, Puerto Rico, Guam)."
NOT_A_WARNING = "Not a warning service: recent precipitation only, no watches or warnings."
# Where NWS radar sees anything, as [west, south, east, north]. Squares outside these are not asked for.
REGIONS: tuple[tuple[float, float, float, float], ...] = (
    (-127.0, 22.0, -65.0, 51.0),     # lower 48
    (-180.0, 50.0, -129.0, 72.0),    # Alaska
    (-162.0, 17.5, -153.0, 23.5),    # Hawaii
    (-68.5, 16.5, -64.0, 19.5),      # Puerto Rico and the US Virgin Islands
    (143.5, 12.5, 146.5, 16.0),      # Guam and the Northern Marianas
)
HALF = math.pi * 6378137.0  # half the width of the web map, in metres

Fetch = Callable[[str], bytes]


class RadarOff(Exception):
    """Weather radar isn't turned on in Settings."""


class RadarUnreachable(Exception):
    """NOAA's radar service couldn't be reached (or the station is dark)."""


def default_fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(req, timeout=15) as r:
        return r.read()


def tile_bounds(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    """[west, south, east, north] in degrees of one web map square."""
    n = 2**z

    def lat(yy: int) -> float:
        return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * yy / n))))

    return x / n * 360 - 180, lat(y + 1), (x + 1) / n * 360 - 180, lat(y)


def tile_mercator(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    """The same square in web mercator metres (EPSG:3857): minx, miny, maxx, maxy."""
    size = 2 * HALF / 2**z
    minx = -HALF + x * size
    maxy = HALF - y * size
    return minx, maxy - size, minx + size, maxy


def covered(z: int, x: int, y: int) -> bool:
    """Whether a square touches any area NWS radar covers."""
    w, s, e, n = tile_bounds(z, x, y)
    return any(w < re and e > rw and s < rn and n > rs for rw, rs, re, rn in REGIONS)


def tile_url(z: int, x: int, y: int) -> str:
    minx, miny, maxx, maxy = tile_mercator(z, x, y)
    return (f"{UPSTREAM}?bbox={minx:.2f},{miny:.2f},{maxx:.2f},{maxy:.2f}&bboxSR=3857&imageSR=3857"
            "&size=256,256&format=png32&transparent=true&f=image")


class Radar:
    def __init__(self, enabled: Callable[[], bool], fetch: Fetch | None = None,
                 clock: Callable[[], float] = time.time):
        self.enabled = enabled
        self.fetch = fetch or default_fetch
        self.clock = clock
        self._lock = threading.Lock()
        self._cache: OrderedDict[tuple[int, int, int], tuple[float, bytes]] = OrderedDict()
        self.last_ok: float | None = None
        self.last_error: str | None = None
        self.last_error_at: float | None = None
        self.requests = 0

    def tile(self, z: int, x: int, y: int) -> bytes | None:
        """A radar image for one map square. None when the square is outside US coverage or zoom range."""
        if not self.enabled():
            raise RadarOff()
        if not (MIN_ZOOM <= z <= MAX_ZOOM and 0 <= x < 2**z and 0 <= y < 2**z) or not covered(z, x, y):
            return None
        now = self.clock()
        key = (z, x, y)
        with self._lock:
            hit = self._cache.get(key)
            if hit and now - hit[0] < TTL_S:
                self._cache.move_to_end(key)
                return hit[1]
        try:
            self.requests += 1
            data = self.fetch(tile_url(z, x, y))
        except (OSError, urllib.error.URLError) as exc:  # DarkError is an OSError too
            self.last_error, self.last_error_at = str(exc) or exc.__class__.__name__, now
            raise RadarUnreachable(self.last_error) from exc
        if not data.startswith(b"\x89PNG"):
            self.last_error, self.last_error_at = "NOAA sent something that isn't an image", now
            raise RadarUnreachable(self.last_error)
        self.last_ok = now
        with self._lock:
            self._cache[key] = (now, data)
            self._cache.move_to_end(key)
            while len(self._cache) > MAX_TILES:
                self._cache.popitem(last=False)
        return data

    def info(self) -> dict[str, Any]:
        """For the map: whether it's on, its limits, and whether NOAA answered lately."""
        now = self.clock()
        if not self.enabled():
            status = "off"
        elif self.last_error_at is not None and (self.last_ok is None or self.last_error_at > self.last_ok):
            status = "down"
        elif self.last_ok is not None:
            status = "live"
        else:
            status = "idle"  # on, but no map has asked for radar yet
        return {"enabled": bool(self.enabled()), "status": status, "last_ok": self.last_ok,
                "last_error": self.last_error if status == "down" else None,
                "last_error_at": self.last_error_at, "host": HOST, "attribution": ATTRIBUTION,
                "coverage": COVERAGE, "not_a_warning": NOT_A_WARNING, "max_age_s": TTL_S, "now": now,
                "min_zoom": MIN_ZOOM, "max_zoom": MAX_ZOOM, "regions": [list(r) for r in REGIONS]}
