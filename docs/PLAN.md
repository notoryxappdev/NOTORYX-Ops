# NOTORYX Ops plan

Status: 2026-12-17. Latest test build 0.1.39 (17 December 2026). Milestones 1-5 are built. Live packets, the map and hazard reports are checked on a real station with a MeshCore radio; see the README for what is and isn't checked on hardware. Changes per build are in [CHANGELOG.md](../CHANGELOG.md).

## Parts

1. **Ops station** (this repo): a headless service plus a local web dashboard. It runs on a Pi, a Mac or Windows (as its own app window) or in Docker, with a MeshCore companion radio over USB, BLE or TCP, and can also read observer packets from MQTT brokers.
2. **Fleet tab in NOTORYX Core** (Core repo): the phone view of your repeaters. It works alone over the companion radio, and syncs history from a station when one is on the network.

## Dashboard pages

| Page | What it shows |
|---|---|
| Live map | Packet routes for all heard traffic, your repeaters ringed, 24 h replay slider |
| Packets | Filterable live feed: time, type, hops, SNR at each observer, decoded detail |
| Channels | Group messages for channels you have keys for |
| My fleet | Admin status of repeaters you own: battery, noise, airtime, uptime, firmware, history graphs |
| Observers | Each observer's health and what it hears |
| Coverage | Measured hex coverage and gaps; terrain coverage maps, link profiles, high ground, what-if relay planning, calibration from measured links |
| Analytics | Activity heatmap, top nodes, prefix collision grid |
| Alerts | Repeater quiet, battery low or falling, firmware behind, prefix clash; to Discord or webhooks |
| Station | Radio link, brokers, polling schedule, retention, backups, storage, self-healing |
| Mesh Doctor | Grades the mesh and finds single points of failure; link map |
| Reach | Trace a route, find a route, who can hear me |
| Field work | Hazard reports, teams, position tracks, offline surveys |
| Linked stations | Repeater health from other stations |

## Rules

- **Airtime first.** Fleet polling uses long intervals and staggered requests. Passive listening and observers come before active polls.
- **Admin passwords stay local.** Stored on the station or phone only, never sent to a cloud service.
- **Bulk settings show a diff and ask before sending.**
- **Clean-room.** Write our own code. Borrow ideas, never code, from other mesh dashboards, and never name them in this repo.
- **Releases** are built by the GitHub "Release build" workflow and published to the public GitHub repository notoryxappdev/NOTORYX-Ops-Releases, which the station's update check reads (since 0.1.39; 0.1.29 to 0.1.38 read a GitLab project).

## Decisions

- Station: Python (MeshCore Python library for the radio, FastAPI, SQLite, MQTT client).
- Dashboard: React + TypeScript + Vite, MapLibre with free OpenStreetMap tiles, uPlot charts.
- Desktop apps: a Swift window on the Mac and a PyInstaller build on Windows, each around the same station.
- License: MIT, so code can move into the MIT NOTORYX apps.
- Order: the station first; the Core Fleet tab comes next and syncs from it.

## Still to do

- Test on hardware: teams on the radio, Meshtastic add-on template apply, and the fleet tools on real repeaters you own.
- Test against a real MQTT observer feed.
- Fleet tab in NOTORYX Core that syncs from a station.
- Signed Mac app.

## Milestones

1. Station skeleton: radio link, SQLite store, packet decode, web server with the Live map and Packets pages.
2. Fleet: repeater login, scheduled status polls, history, alerts.
3. Observers over MQTT, Analytics, prefix collision grid.
4. Coverage and planning.
5. Mac app and Pi installer, first release on NOTORYX-Ops-Releases.
