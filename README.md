<p align="center"><img src="docs/images/banner.png" alt="NOTORYX Ops" width="100%"></p>

# NOTORYX Ops

Network dashboard and infrastructure station for MeshCore.

NOTORYX Ops runs on a Raspberry Pi, a Mac (as its own app window) or in Docker, next to a MeshCore companion radio. Open the dashboard in any browser on your network.

![Live map with range rings and the live packet feed](docs/images/screenshots/live-map-rings.png)

## What it does

- **Live map:** every packet heard by the station radio and by observers on MQTT brokers, drawn as routes on the map as it arrives, with a 24-hour replay, range rings around your station, faded stale nodes and an ignore list for noisy ones. When the feed is empty or thin, the map says whether a source is unreachable (radio unplugged, broker or observer down, with when it was last healthy) or the mesh is just quiet. An optional NOAA/NWS weather radar layer (US only, off by default, not a warning service) can go under the mesh.
- **CoreScope servers:** add your area's public CoreScope server and see what the whole network hears, with no MQTT broker of your own. The live feed comes in as it happens, the packets missed while the station was off are fetched when it reconnects, and the server's node list fills the map in seconds on a new station. Observations already heard over MQTT are not counted twice. Read only: nothing from the station radio is sent.
- **Direct messages:** chat with any node in the station radio's contacts from the Messages page. Each message shows sending, sent and delivered (with the round-trip time), retries up to three times with a flood on the last try, and lists the repeaters that passed it on and the observers that heard it.
- **Packets, nodes and observers:** a packet feed with a decoder, a node list with type, prefix, last heard, best SNR and position, and the health of each observer.
- **Channels and SARNEG:** messages on every channel the station has a key for. Enter your team's SARNEG code word (or paste the share text from the NOTORYX phone apps) and click any `[SARNEG]` message to read its numbers. The word stays in that browser and is never sent to the station. Ops decodes only; it doesn't send SARNEG. SARNEG is not encryption.
- **Fleet:** logs in to the repeaters you own and tracks battery, noise floor, airtime, uptime, neighbours and firmware over time. Alerts go to Discord, your phone (ntfy) or a webhook when a repeater goes quiet, its battery is low or falling, its firmware is behind, or two repeaters share a prefix. Bulk settings show the current values before changing one setting on several repeaters.
- **Coverage and planning:** measured coverage hexes, plus coverage worked out from real elevation (Copernicus DEM), link profiles with line of sight, Fresnel zone and a link budget, a high-ground finder and relay planning that shows the area a new relay would add. Predictions can be calibrated against links the station has heard.
- **Field work:** hazard reports (flooded road, fallen tree, power line down and more) sent and received as plain channel messages any MeshCore app can read, teams on their own private channels with position tracks, and an offline survey mode for phones that saves each spot and uploads it later. CSV and GPX survey imports.
- **SOS alarm and team status:** an SOS from the NOTORYX phone apps fills every open dashboard page with an alarm showing who, where and when. It stays until an operator acknowledges it, and the acknowledgement is recorded with who and when. The Field work page lists each team member's latest check-in (I'm OK, At camp, Delayed, Heading back, Need help, SOS) and warns when someone is overdue.
- **Go dark:** one admin switch stops the station transmitting and cuts every outgoing connection until you press Go live. It stays set through a restart, and receiving keeps working. See [SOS alarm, team status and Go dark](docs/USER_GUIDE.md#sos-alarm-team-status-and-go-dark).
- **Analytics:** packet counts, a 7-day activity grid, packet types, busiest relays, most active nodes and a one-byte prefix clash check.
- **Accounts and integrations:** optional sign-in with viewer, operator and admin roles (the admin token keeps working for scripts), GeoJSON and GPX exports, Prometheus metrics at `/metrics`, a read-only public map at `/public` with rounded positions (off by default), Home Assistant sensors over MQTT discovery, and a PostgreSQL archive (`pip install "notoryx-ops[postgres]"`).
- **Sharing, only if you turn it on:** nothing the radio hears leaves the station by default, and the Station page lists every outgoing connection. Two switches add your station to public numbers: 7-day counts to a stats relay every 15 minutes, and a 5-minute summary to sentinel.meshmayhem.org (packets heard, best signal, most hops and short scrambled node IDs) for the "NOTORYX network" numbers on meshmayhem.org. Neither sends names, messages, keys or positions. See [What the station sends out](docs/USER_GUIDE.md#what-the-station-sends-out).
- **Looks:** BLACKOUT (the default), Aurora, Ember, Nebula, Graphite and Sandstone. The map, node, route, signal and chart colours change with the look.
- **Meshtastic add-on (optional, GPL-3.0):** remote admin of Meshtastic nodes over the air, settings templates with compliance checks, a Meshtastic⇄MeshCore channel bridge, and direct messages with delivery receipts. See [the add-on](addons/meshtastic/).
- **Reticulum add-on (optional):** a Reticulum address for the station and end-to-end encrypted LXMF direct messages with delivery proof, over the local network or hubs you choose. See [the add-on](addons/reticulum/).

## Screenshots

All screenshots are from demo mode with made-up nodes.

| | |
|---|---|
| ![Nodes](docs/images/screenshots/nodes.png) **Nodes** with type, prefix, last heard and best SNR | ![Packets](docs/images/screenshots/packets.png) **Packets** from every observer |
| ![Channels with SARNEG decoding](docs/images/screenshots/channels-sarneg.png) **Channels** with SARNEG messages decoded | ![Fleet](docs/images/screenshots/fleet.png) **My fleet**: battery, noise, SNR, uptime and firmware |
| ![Field work](docs/images/screenshots/field-reports.png) **Field work**: hazard reports on the map, teams and surveys | ![Coverage](docs/images/screenshots/coverage.png) **Coverage** from measured links, terrain and relay planning |
| ![Analytics](docs/images/screenshots/analytics.png) **Analytics** for the last 24 hours and 7 days | ![Settings](docs/images/screenshots/settings-looks.png) **Settings** with the six looks |
| ![Meshtastic add-on](docs/images/screenshots/meshtastic-addon.png) **Meshtastic add-on** page (radio not connected) | |

## Status

Test builds. The latest is **0.1.40 test 40** (17 December 2026) with the Meshtastic add-on 0.1.7, from [NOTORYX-Ops-Releases](https://github.com/notoryxappdev/NOTORYX-Ops-Releases/releases). Recent additions include: an **SOS alarm**, a **team status board** and a **Go dark** switch, a **packet trace** on the live map, **battery forecasts** and **clock checks** for repeaters, a **Linked stations** page, the **Mesh Doctor** (grades the mesh and finds single points of failure) with a link map, a **time machine** for the map, a smarter relay planner, quieter alerts and steadier fleet checks, a self-healing station with a Storage card, a first-run setup guide, an **Update available** notice in the sidebar, alerts to phones through **ntfy**, a Windows app, and the opt-in "Share with meshmayhem.org" switches. Earlier builds added the node telemetry chart, reachability labels, Who Relays Me, relay attribution, battery % on nodes, path trace, node clustering, region labels and the contact-key change warning.

Checked on a real station with a MeshCore radio: live packets, the map, stale nodes, the ignore list, range rings, and hazard reports on a test channel. The Meshtastic add-on was checked with two Meshtastic radios: remote reads and writes, reboot, and the bridge both ways. Not checked on hardware yet: teams on the radio, add-on template apply, and the fleet tools on real repeaters. See [docs/USER_GUIDE.md](docs/USER_GUIDE.md) and [docs/PLAN.md](docs/PLAN.md).

## Try it without a radio

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
(cd web && npm ci && npm run build)
.venv/bin/notoryx-ops run --demo --open
```

Demo mode fills the dashboard with made-up traffic and a pretend fleet. Nothing is sent over the air.

## Layout

| Path | What it is |
|---|---|
| `src/notoryx_ops/decoder.py` | Packet decoder (written from the public packet format) |
| `src/notoryx_ops/channels.py` | Channel keys and group message decryption |
| `src/notoryx_ops/radio.py` | Companion radio link (USB, Bluetooth, TCP) |
| `src/notoryx_ops/mqtt_ingest.py` | Observer packets from MQTT brokers |
| `src/notoryx_ops/fleet.py` | Repeater polling, history, bulk settings |
| `src/notoryx_ops/alerts.py` | Alert rules, Discord and webhook delivery |
| `src/notoryx_ops/analytics.py` | Overview, heatmap, prefixes, links, coverage |
| `src/notoryx_ops/terrain.py` | Elevation tiles, radio path model, coverage, high points, relay planning |
| `src/notoryx_ops/planning.py` | Terrain API and calibration from measured links |
| `src/notoryx_ops/field.py` | Field reports, teams, position tracks, surveys |
| `src/notoryx_ops/addons.py` | Loader for optional add-on packages |
| `addons/meshtastic/` | Meshtastic add-on (GPL-3.0, its own package) |
| `addons/reticulum/` | Reticulum add-on (MIT, its own package; installs Reticulum and LXMF) |
| `src/notoryx_ops/auth.py` | Accounts, roles and sign-in sessions |
| `src/notoryx_ops/integrations.py` | Exports, metrics, public map, Home Assistant, PostgreSQL |
| `src/notoryx_ops/netstats.py` | Opt-in 7-day counts for a stats relay |
| `src/notoryx_ops/battery.py` | Battery charge curves, time-left forecasts and clock offsets |
| `src/notoryx_ops/linked.py` | Opt-in linked stations: encrypted fleet health shared by group code |
| `src/notoryx_ops/netshare.py` | Opt-in 5-minute summary of what the station radio hears |
| `src/notoryx_ops/privacy.py` | The list of everything that can leave the station (checked on every build) |
| `src/notoryx_ops/server.py` | Web API and live updates |
| `web/` | Dashboard (React, MapLibre, uPlot) |
| `web/src/themes.ts` | The looks (BLACKOUT is the default) |
| `web/src/sarneg.ts` | SARNEG decoding, same format as the NOTORYX phone apps |
| `packaging/` | Docker and Raspberry Pi installer |
| `macos/` | Native Mac app (Swift window around the dashboard; Quit stops the station) |
| `docs/images/` | README banner and screenshots |

## Development

```bash
.venv/bin/notoryx-ops where   # where the config and data live
.venv/bin/pytest -q
.venv/bin/ruff check src tests
cd web && npm run dev     # dashboard on :5173, proxied to a station on :8484
```

## Downloads

Builds are published on the NOTORYX-Ops-Releases repo, not here. The **Release build** workflow makes the wheel, Raspberry Pi bundle, Docker bundle, Mac app and `SHA256SUMS`.

## Clean-room rule

All code here is written from scratch. Ideas may come from other mesh tools, but no code is copied from them, and they are not named in this repo. The MeshCore Python library (MIT) is used as a dependency for the radio link.

## License

MIT. See [LICENSE](LICENSE).

**Add-ons** are separate packages with their own licence. The optional [Meshtastic add-on](addons/meshtastic/) (remote admin, templates and compliance checks, and a Meshtastic⇄MeshCore bridge) is GPL-3.0 because it uses the Meshtastic Python library; NOTORYX Ops works without it, and its own code stays MIT. The optional [Reticulum add-on](addons/reticulum/) is MIT itself, but installs Reticulum and LXMF, which are under the Reticulum License (MIT terms plus conditions on use).

Elevation data: Copernicus DEM, © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018, provided under COPERNICUS by the European Union and ESA. Tiles are downloaded on first use of an area; nothing is bundled.

---
🛠️ AI-assisted: built with Anthropic's Claude, directed and reviewed by [BaconDisk22](https://github.com/BaconDisk22). Checked by automated tests and CI; review before relying on it.
