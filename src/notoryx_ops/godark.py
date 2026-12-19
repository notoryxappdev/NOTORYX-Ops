"""Go dark: one switch that stops the station transmitting and cuts every connection out.

While dark the station still listens. Its radio keeps receiving, packets are stored and the
dashboard keeps working on the local network. What stops:

  * everything the station asks its radio to send: channel messages, field reports, fleet
    polls, clock sync, bulk settings, traces, route finding and "who hears me";
  * radio sharing, so no app can key the radio through the station;
  * every flow listed in privacy.py: alerts to Discord, ntfy or a webhook, MQTT feeds,
    Home Assistant, the PostgreSQL archive, both meshmayhem.org summaries, linked stations,
    the public map, elevation and base map downloads, weather radar, and update checks.

The switch is saved in the station's database, so a restart, a crash or a power cut leaves
the station dark until someone turns it back on with "Go live".

An SOS heard while dark still raises the alarm on every open dashboard. It is not sent to
Discord, ntfy or a webhook while dark. If it is still unacknowledged when the station goes
live, it is sent then.

What this can't do: a radio's own firmware decides some transmissions by itself (for
example the acknowledgement of a direct message addressed to it, or a Meshtastic radio
passing on other people's packets and sending its own node info). The station doesn't
start any of those and can't stop them. For full radio silence, power the radio off.

The flag lives at module level as well as in the database, so the lowest layers (the radio
link and the HTTP helper) can refuse without being handed the station.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

from .store import Store

KEY = "go_dark"
TX_MESSAGE = "The station is dark, so it isn't transmitting. An admin can turn that off with Go live."
NET_MESSAGE = "The station is dark, so nothing leaves it. An admin can turn that off with Go live."

_dark = False


class DarkError(ConnectionError):
    """An outgoing connection was refused because the station is dark."""

    def __init__(self, message: str = NET_MESSAGE):
        super().__init__(message)


def is_dark() -> bool:
    return _dark


def check_network() -> None:
    """Call before opening any connection out. Raises while the station is dark."""
    if _dark:
        raise DarkError()


def _set(on: bool) -> None:
    global _dark
    _dark = bool(on)


class GoDark:
    """The saved switch. One per station; creating it loads the saved state."""

    def __init__(self, store: Store):
        self.store = store
        self.state: dict[str, Any] = {"dark": False, "since": None, "by": None}
        row = store.one("SELECT value FROM meta WHERE key = ?", (KEY,))
        if row:
            try:
                saved = json.loads(row["value"])
                self.state = {"dark": bool(saved["dark"]), "since": saved.get("since"), "by": saved.get("by")}
            except (ValueError, TypeError, KeyError):
                # A saved switch that can't be read is treated as on: staying quiet is the safe mistake.
                self.state = {"dark": True, "since": None, "by": None}
        _set(self.state["dark"])

    @property
    def active(self) -> bool:
        return bool(self.state["dark"])

    def set(self, on: bool, by: str) -> dict[str, Any]:
        self.state = {"dark": bool(on), "since": time.time(), "by": by}
        self.store.x("INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                     (KEY, json.dumps(self.state)))
        _set(on)
        self.store.audit("go_dark" if on else "go_live", {"by": by})
        return self.view()

    def view(self) -> dict[str, Any]:
        return dict(self.state)


# Requests refused while dark, before they reach the radio or the network: (methods, path pattern).
# The radio link and the HTTP helper refuse too; this list gives the dashboard one clear answer
# and stops work that would only fail half way through.
BLOCKED: tuple[tuple[tuple[str, ...], re.Pattern[str]], ...] = tuple(
    (methods, re.compile(pattern)) for methods, pattern in (
        (("POST",), r"^/api/channels/send$"),
        (("POST",), r"^/api/dms/[0-9a-fA-F]+$"),  # sending a direct message (not marking one read)
        (("POST",), r"^/api/reach/(trace|route|who-hears-me)$"),
        (("POST",), r"^/api/fleet/poll$"),
        (("POST",), r"^/api/fleet/\d+/clock-sync$"),
        (("POST",), r"^/api/fleet/bulk/(preview|apply)$"),
        (("POST",), r"^/api/linked/(create|join|sync)$"),
        (("POST",), r"^/api/integrations/"),
        (("POST",), r"^/api/alerts/test$"),
        (("GET", "POST"), r"^/api/updates(/download)?$"),
        (("POST",), r"^/api/addons/[^/]+/install$"),
        (("POST",), r"^/api/maps/packs$"),
        (("GET",), r"^/api/public/"),
        # The Meshtastic add-on: sending, and remote admin (every call goes over the air).
        (("POST",), r"^/api/addons/[^/]+/send$"),
        (("GET", "POST"), r"^/api/addons/[^/]+/nodes/\d+/"),
        (("POST",), r"^/api/addons/[^/]+/templates/\d+/(check|apply)$"),
        # Any add-on: sending a direct message (not marking one read), and announcing on a network.
        (("POST",), r"^/api/addons/[^/]+/dms/[^/]+$"),
        (("POST",), r"^/api/addons/[^/]+/announce$"),
    )
)


def blocks(method: str, path: str) -> bool:
    """Whether this request is refused while the station is dark."""
    return any(method.upper() in methods and pattern.search(path) for methods, pattern in BLOCKED)
