# Changelog

What changed in each NOTORYX Ops build. Test builds are published as `v<version>-test.<n>`.
Written from the git history; versions with no notes were version bumps that shipped the changes above them.

## Unreleased

- **Source down or just quiet:** an empty map or packet list now says whether a source can't be reached (station radio unplugged, MQTT broker or CoreScope server down, an observer that stopped reporting) or everything is connected and the mesh is quiet. Each source and observer shows its status and when it was last healthy: in the live map's key, on the Observers page, and on the Station page. MQTT status messages count as an observer's sign of life. New `/api/sources`.
- **Weather radar (optional, off by default):** NOAA/NWS radar under the mesh on the live map, fetched by the station so it shows in **What leaves this station** while on. US only (lower 48, Alaska, Hawaii, Puerto Rico, Guam), refreshed every 2 minutes, and labelled as not a warning service. The map says when NOAA stops answering, so no radar isn't read as no rain. Turn it on in Settings › Weather radar.
- **Meshtastic direct messages** (Meshtastic add-on): a Meshtastic tab on the Messages page. Each message you send shows what the radio proved: sent, passed on by a neighbour, delivered (the recipient's receipt, with the round trip time and the hops it came back over), not delivered with the firmware's reason, or no receipt. Reply to an incoming message as a threaded reply. A sender's name on a Meshtastic channel opens a direct message to them. Channel posts and direct messages share one airtime limit, and nothing goes out while the station is dark.
- **Reticulum add-on (new, optional):** gives the station a Reticulum address and end-to-end encrypted LXMF direct messages, on a Reticulum tab of the Messages page. Peers heard on the local network or through hubs you choose are listed with their names and hop counts. Each message you send shows finding a path, sent, then delivered when the recipient's signed delivery proof comes back, or not delivered with the reason. Off until an admin turns it on. Go dark stops Reticulum completely, including local-network discovery. Check-ins and SOS messages over Reticulum reach the SOS alarm. The add-on's code is MIT. It installs Reticulum and LXMF, which are under the Reticulum License. See [the add-on](addons/reticulum/).
- **For add-on authors:** an add-on can list what it sends out of the station (`flows()`, shown under **What leaves this station**) and is told about Go dark and Go live (`on_dark`). Go dark now refuses every add-on's direct-message sends and announces.
- Neither feature has been tested on real radios or between two real stations yet. The Reticulum add-on's tests include two real Reticulum workers that exchange a message over TCP on one computer.

## 0.1.40 (17 December 2026)

- **SOS alarm:** an SOS from the NOTORYX phone apps fills every open dashboard page, and the kiosk screen, with an alarm showing the sender, their position if there is one, and the time. It stays until an operator acknowledges it, and who acknowledged it and when is saved. Repeats from the same sender update the one alarm. It also goes to Discord, ntfy and the webhook at the highest priority. A Need help check-in raises the same alarm.
- **Team status:** the Field work page lists each team member's latest check-in (I'm OK, At camp, Delayed, Heading back, Need help, SOS) and when it arrived. Set a check-in interval for a team to be warned, on the board and by an alert, when someone is overdue.
- **Go dark:** an admin switch on the Station page stops the station transmitting and cuts every outgoing connection until Go live. It stays set through a restart, a banner shows on every page, and receiving keeps working. An SOS while dark still alarms on screen; it is sent to alert channels only after Go live, if nobody acknowledged it by then.
- Direct messages to the station radio are now read for SOS and check-ins.
- Demo mode has a made-up search team, check-ins and a **Send a demo SOS** button.
- Not yet tested on real radios.

## 0.1.39 (17 December 2026, not published)

This version was never published. Its changes first ship in 0.1.40.

- Updates: the station now checks for updates on the **GitHub releases page** (notoryxappdev/NOTORYX-Ops-Releases). Downloads are still checked against the release's checksums. The Mac app's Help links point there too.
- Live map: **click a packet** in the list to open its detail: packet hash, type, flood or direct route, hop count, channel, sender where the packet carries one, and every copy the station heard with its time, observer, SNR and RSSI. The hash and the path are selectable text, each with a **Copy** button.
- Live map: the picked packet's **path is drawn on the map**, hop by hop with numbered stops, and other routes fade until you close it. Each hop shows the repeater's name when only one node fits its hash, and says so when several nodes share it. Legs that skip a hop with no single known place are dotted. It keeps working while packets arrive, while the list is paused and in the time machine.
- Live map: a node's popup now shows its **full public key** with a Copy button and its **recent packets** (sent by it or passed on by it). Click one to follow that packet.
- Packets: **Open in Packets** from the detail lists only the copies of that packet (`/packets?hash=...`), with the raw bytes and full decode.

## 0.1.38 (14 December 2026)

- Channels: **names for hashtag channels** the station hears but has no key for. A hashtag channel's key is made from its name, so the station tests a built-in list of common names against packets it has stored, and shows a name only when it really unlocks a packet. Found channels get an **Add** button.
- Channels: a **Try hashtag names** box for your own guesses. Private channels use a random key and cannot be named this way.

## 0.1.37 (14 December 2026)

- Channels: when the station can read a channel but the station radio does not have it, the page now says so and shows an **Add to radio** button. One click puts the channel in a free slot on the radio so you can send. Nothing goes on air. Before, sending just failed with a message that pointed to a button the page did not have.

## 0.1.36 (13 December 2026)

- Channels: a MeshCore message you send **shows straight away** as "This station". It says "sent, not heard back yet" until a repeater passes it on, then "heard back" with the hop count and how many copies the station heard.
- Channels: a dot marks channels with **new messages** since you last opened them (MeshCore and Meshtastic).
- Meshtastic add-on 0.1.7: a new message is added to the open chat on its own. The page no longer fetches the whole list for each one.
- Mac app: the station log is **kept small**. Past 2 MB it is set aside when the app starts, and two older files are kept.
- More automatic tests for the dashboard, and the release build now runs them.

## 0.1.35 (12 December 2026)

- Channels: the message list scrolls inside its own box and opens on the newest message, so the **send box is always in view** (MeshCore and Meshtastic tabs). It follows new messages unless you have scrolled back to read.

## 0.1.34 (12 December 2026)

- Alerts can go to phones through **ntfy**.
- Dashboard: each page loads its code when first opened, and polling stops while the tab is hidden.
- Map packs: the file is always closed on import and export (Windows fix).

## 0.1.33 (4 December 2026)

- Sidebar: an **Update available** notice above the look button.
- Mac app: its Python checks run in isolated mode, so starting it no longer asks for access to the Desktop folder.

## 0.1.32 (4 December 2026)

- Quieter alerts, steadier fleet checks, and planning a repeater.

## 0.1.31 (4 December 2026)

- **Battery forecasts** and **clock checks** for repeaters.
- **Linked stations** page, with a shared repeater health module.
- Demo mode: seeded battery history per repeater, invented linked stations, and answers to clock sync.

## 0.1.30 (3 December 2026)

- **Mesh Doctor**: grades the mesh and finds single points of failure, with a link map.
- First-run setup guide.
- Self-healing station and faster, tidier storage; Storage and Self-healing cards on the Station page.
- Mac app watchdog and a health banner.
- Polish pass, a **time machine** for the map, and a smarter relay planner.
- The release build makes the Windows app.

## 0.1.29 (3 December 2026)

- **Windows app** (PyInstaller).
- Release files are built on GitHub and published to the GitLab releases project; the station checks GitLab for updates.

## 0.1.28 (28 November 2026)

- One "Share with meshmayhem.org" card in Settings for both sharing switches.

## 0.1.27 (28 November 2026)

- Opt-in network activity summary for the live numbers on meshmayhem.org (off by default).
- The version is set in all four places, so the build reports the right number.

## 0.1.26 (28 November 2026)

- Sensor telemetry: subscribe to it and keep the latest reading per node.
- **Who Relays Me** panel from stored relay paths.
- Relay attribution on channel messages.
- Reachability label on each node (two-way, heard me, no answer).
- Battery percentage in the fleet view.
- RSSI and SNR stats per node since boot.
- Passive path trace for fleet repeaters.
- Sender region on channel messages.
- Contact-list capacity warning.
- Node clustering on the map, done on the station.

## 0.1.19 to 0.1.24 (25 to 27 November 2026)

- Meshtastic nodes on the Live map.
- Update checks no longer use the rate-limited GitHub API.
- **Reach** page: trace a route, find a route (from the radio's contacts), and who can hear me.
- **Offline maps**: the base map kept on the station, downloadable map packs, MBTiles import and export.
- Privacy check in CI: every network path is declared and radio data stays home by default.
- **Kiosk screen** for a desk or wall touchscreen.
- Help > User Guide points to the public copy.

## 0.1.12 to 0.1.18 (24 to 25 November 2026)

- Find and connect radios from Settings and the Meshtastic page.
- Never show an old dashboard after an update; update progress shows and never hangs on the way out.
- Update the app and manage add-ons from Settings; add-ons survive a Mac app update.
- Send channel messages from the Channels page.
- Station radio health and a radio-lost alert.
- Watch repeaters you don't own.
- Share the station radio with one app over Wi-Fi (port 5050 by default).
- Kilometres or miles setting.
- Meshtastic tabs on the Nodes and Channels pages.
- Missed repeater status replies are retried once.

## 0.1.10 and 0.1.11 (22 November 2026)

- Share live network stats with a stats relay (opt-in).
- Meshtastic add-on page follows the dashboard look.

## 0.1.8 and 0.1.9 (21 November 2026)

- **SARNEG** decoding on the Channels page, same format as the NOTORYX phone apps.
- **BLACKOUT** look, now the default, with its icon set.

## 0.1.5 to 0.1.7 (19 November 2026)

- Terrain coverage, link profiles and relay planning.
- Accounts and roles, exports, Prometheus metrics, the public map, Home Assistant and PostgreSQL.
- Field work: mesh reports, teams, position tracks and offline surveys.
- Add-on loader, and the Meshtastic add-on (GPL-3.0) as its own package.
- The station radio's channel slots are left alone unless asked.
- Advert positions off the globe are ignored.

## 0.1.1 to 0.1.4 (18 to 19 November 2026)

- Native Mac app window.
- Looks with a picker.
- Settings page.
- Stale nodes, ignore list and range rings.
- Packet times show AM/PM and the day.

## 0.1.0 (18 November 2026)

- Station core: packet decoder, channels, SQLite store, radio link, MQTT observers, fleet, alerts, analytics and the web API.
- Dashboard, Pi and Docker packaging, CI and the user guide.
