# NOTORYX Ops user guide

## Install

### Raspberry Pi (or any Debian-based Linux)

1. Download `notoryx-ops-<version>-pi.tar.gz` and unpack it on the Pi.
2. In that folder run `sudo ./install.sh`. It installs the station as a service called `notoryx-ops`.
3. Edit `/etc/notoryx-ops/config.toml` to set your radio, then `sudo systemctl restart notoryx-ops`.
4. Open `http://127.0.0.1:8484` on the Pi. To open it from another computer, set `host = "0.0.0.0"` and an `admin_token` first.

Logs: `journalctl -u notoryx-ops -f`

#### Desk or wall screen (kiosk)

With a touchscreen on the Pi, the station can run its own screen with no computer:

1. After `install.sh`, run `./kiosk.sh` as the user who signs in to the desktop (not with sudo).
2. Restart the Pi. Chromium opens `http://127.0.0.1:8484/kiosk` full screen: the live map with a big status bar (radio, battery, packets a minute, nodes today, alerts, clock).
3. Turn off **Screen Blanking** in Raspberry Pi Configuration › Display. The kiosk dims itself at night instead; tap to wake it. **Menu** sets dimming to at night, always or never, and goes back to the full dashboard.
4. Left alone for 2 minutes, the screen goes back to the live map.

`./kiosk.sh --remove` takes it out again. Any browser can open `/kiosk` too.

### Mac

1. Install Python 3.10 or newer from python.org if you don't have it.
2. Download `notoryx-ops-<version>-mac.zip`, unzip it and move **NOTORYX Ops** to Applications.
3. The app isn't signed yet: the first time, right-click it and choose **Open**.
4. It sets itself up on first launch (about a minute), starts the station and shows the dashboard in its own window. Closing the window keeps the station running; click the Dock icon to bring it back. **Quit** (Cmd-Q) stops the station. **Stop station** on the Station page stops it too and offers to start it again.
5. The NOTORYX Ops menu has Edit Settings, Show Station Log and Start or Restart Station. The Go menu jumps to each page (Cmd-1 to Cmd-9), and View has zoom, reload and Open in Browser.

Settings: `~/Library/Application Support/NOTORYX Ops/config.toml`. Log: `station.log` in the same folder. The Mac app keeps it under about 2 MB; older entries are in `station.log.1` and `station.log.2`.

### Docker

1. Download `notoryx-ops-<version>-docker.zip` and unzip it.
2. Run `docker compose up -d` in that folder.
3. Settings are in `data/config.toml`. Because requests come from the Docker network, set an `admin_token` to make changes from the dashboard.

## Settings

Open **Settings** in the sidebar (Cmd-, in the Mac app). It has the look and distance units, the radio (with **Find ports** for USB and **Scan** for Bluetooth), channels, fleet checks, alerts (with **Send a test alert**), MQTT brokers, station and access. **Save** applies changes right away; only the listen address and port wait for a restart. Passwords, tokens and webhook links are never shown again after saving.

Everything is stored in a settings file you can also edit by hand. The main parts:

| Section | What to set |
|---|---|
| `[station]` | Name, web port, `host`, `admin_token`, how long to keep packets, `stale_after_hours` (0 = off, 1, 6, 24, 72 or 168) |
| `[radio]` | `transport` = `serial`, `ble`, `tcp` or `none`, plus the port, Bluetooth address or TCP host |
| `[channels]` | Channel keys to decrypt: `"public"`, `"#hashtag"` or `"Name=32 hex digits"` |
| `[fleet]` | Poll interval (minimum 5 minutes), spacing between repeaters, quiet hours, low battery volts, expected firmware |
| `[alerts]` | Discord webhook URL, ntfy topic URL (phone notifications) and access token, generic webhook URL and its signing secret |
| `[[mqtt]]` | One block per broker that carries observer packets |
| `[integrations]` | Public map, metrics token, and the two sharing switches `stats_push` and `network_share` (both `false` until you turn them on) |

Restart the station after editing the file by hand.

### Distance units

**Look and units → Distances** switches every page between **Kilometres and metres** and **Miles and feet**: range rings, Coverage hex sizes, radii, heights and areas, link lengths, survey accuracy and the public map's position detail. Heights you type are converted to metres for the station. The choice is saved in this browser; until you pick one, browsers set to the United States start in miles.

### Stale and ignored nodes

**Mark nodes stale after** (Off, 1 h, 6 h, 24 h, 3 days or 7 days; default 24 h) labels any node or observer not heard for that long as **stale · age** with a clock icon, and fades it on the Live map. A node never heard yet is never stale, and neither is one whose time can't be trusted (0, before 2020, or more than a day ahead, as from a radio whose clock was never set): it shows "unknown" instead of an age. The fleet's own **Quiet after** alert is separate and unchanged.

**Ignore** a node from the Nodes page, its Live map popup, a packet's detail or the Analytics advert table. Ignored nodes are hidden from the map, node and packet lists and analytics, and never raise alerts; any open alerts about one are cleared. Their packets are still stored. The **Ignored nodes** card in Settings lists them with **Show again**. Ignoring needs the admin token like any other change. Only packets that carry a node's full key (adverts) can be tied to it; other packets name their sender by one byte, which several nodes can share, so those stay visible.

## Pages

- **Live map:** every node with a known position, links between them (colour = signal), and routes drawn as packets arrive. Your repeaters have a ring, red when quiet. Stale nodes are faded and labelled. **Show range rings** draws four distance rings, with spokes every 45° and N/E/S/W tags, around the station radio's position, sized to the part of the map the panels and controls leave clear, with every label kept in that part; the choice is saved in this browser. **Replay last 24 h** plays back the day at up to 300× speed. **Click a packet** in the list to follow it: a panel shows its hash, route, hops, channel and every copy heard (time, observer, SNR, RSSI), and its path is drawn on the map with numbered stops while other routes fade. A hop is named only when one node fits its hash; a hash that several nodes share is marked **shared** and left off the line, and the leg that skips it is dotted. A flood packet lists the repeaters it already passed; a direct packet lists only the hops still ahead. Pick another copy in the panel to draw that copy's path, **Close** (or Esc) to bring the live view back. A node's popup shows its full public key and its recent packets, each of which can be followed the same way.
- **Packets:** live feed with filters. Click a packet for its decoded fields, every observer that heard it, and the raw bytes. **Decode a packet** decodes pasted hex.
- **Nodes:** every node the station has heard, with type, prefix, last heard and a stale label, plus **Ignore**.
- **Messages:** direct messages. The MeshCore tab uses the station radio. With the Meshtastic add-on, a **Meshtastic** tab sends through the Meshtastic radio: each message shows *sent*, *passed on* (a neighbour relayed it), *delivered* (the recipient's receipt, with the round trip time), *no receipt* or *not delivered* with the reason, and **Reply** answers a message as a threaded reply. With the Reticulum add-on, a **Reticulum** tab sends end-to-end encrypted LXMF messages: *finding a path*, *sent*, then *delivered* once the recipient's signed proof comes back. See [Reticulum](#reticulum).
- **Channels:** messages on channels you have keys for, and hashes of other channels heard. The station can read a channel from its key alone, but it can only send on a channel the station radio holds. If the radio does not have it, the page shows **Add to radio**. Under **Other channels heard**, the station names hashtag channels it can work out from a built-in list of common names, and you can try names of your own. A name is shown only when it really unlocks a stored packet. Private channels cannot be named.
- **My fleet:** repeaters you own. Add one by picking it from repeaters the station has heard, with its admin password. Click a row for battery, noise and airtime history and its neighbours. If a login gets no answer, the station forgets the stored path to that repeater and tries once more before it counts the check as failed. The panel shows how many checks were answered, and the last neighbour list the repeater actually sent. **Bulk settings** reads each repeater's current value, shows what would change, and sends only after you confirm.
- **Observers:** each radio feeding the station, how much it hears and its average signal, with a stale label when it has gone silent for longer than the stale setting.
- **Coverage:** hexes where a node was heard directly, coloured by best SNR, and nodes far from every known repeater.
- **Analytics:** totals, a weekday-by-hour activity map, packet types, busiest relays and senders, and the 256 one-byte prefixes with clashes and free ones.
- **Link map:** who hears whom, coloured by signal, and the single points of failure. **Plan a repeater** lets you click a spot for a new repeater, pick how far it would hear, and see which nodes would gain a backup route and which single points of failure would go away. It assumes the new repeater hears every ticked repeater both ways, so untick any it could not really hear and check the spot with Coverage. Nothing is saved or sent.
- **Alerts:** open and cleared alerts. Alerts clear on their own once the problem is gone. A prefix clash raises an alert only when one of your own repeaters shares its prefix; clashes between other people's repeaters are listed under Analytics.
- **Station:** radio and broker state, decoding counts, fleet check timing, and Stop station.
- **Settings:** everything you can change. See above.

## Airtime

Every fleet request goes over the air. By default each repeater is polled every 30 minutes with 20 seconds between repeaters. A poll is a login plus a status request (asked once more if the first reply never comes); firmware is read once a day and neighbours every 6 hours. Raise `poll_minutes` on a busy mesh.

## Security

- Admin passwords and channel keys stay in the station's database and settings file, both readable only by the station user.
- Without an `admin_token`, changes are only accepted from the station computer itself. With one, every change needs it.
- The dashboard has no login for reading. Keep it on your own network.

## What the station sends out

Nothing your radio hears leaves the station unless you turn a feature on. The **Station** page lists every outgoing connection under **What leaves this station**, with whether it is on and where to switch it. Every build checks that no other code can reach the network.

Two optional switches send numbers for public pages. Both are off until you turn them on in **Settings → Sharing → Share with meshmayhem.org**. A switch you have ticked but not saved says so, and each one shows when it last sent:

- **7-day totals** sends 7-day counts (repeaters, nodes, countries, links) to a stats relay every 15 minutes, with a short key prefix and a country code per node. It needs the relay's address and a token from the relay owner. No names, positions, messages or fleet data are sent, and ignored nodes are left out.
- **Live activity** adds what your station radio hears to the "NOTORYX network" numbers on meshmayhem.org. While it is on, the station sends sentinel.meshmayhem.org one summary every 5 minutes with radio traffic: how many packets it heard, the best signal, the most hops and a short scrambled ID for each node whose advert it heard, so a node heard by several stations is counted once. No message text, names, keys or positions are sent, and nothing names your station or its radio, but the server sees your internet address. It keeps a scrambled form of that address for a day to limit how often one address can send, and the summaries for 30 days. Packets from MQTT feeds and the station radio's own packets are not counted. A summary that can't be sent is dropped; only its node IDs wait for the next one. Turning the feature off stops sending and drops anything not yet sent. In the settings file it is `network_share` under `[integrations]`.

### Weather radar

**Settings → Sharing and integrations → Weather radar** (off by default) adds NOAA/NWS radar to the live map. Once it is on, each browser picks **Show weather radar** in the map key. The station fetches the radar images from mapservices.weather.noaa.gov for the map squares you look at, so NOAA learns roughly which area you are viewing; nothing the radios hear is sent. It shows in **What leaves this station** while it is on, and Go dark cuts it.

- **US only:** the lower 48, Alaska, Hawaii, Puerto Rico and Guam. Squares outside that are never requested.
- **Not a warning service.** It shows where the radars saw precipitation a few minutes ago, refreshed every 2 minutes, and no watches or warnings.
- If NOAA stops answering, the map says **Radar unreachable** with when the last image came, so an empty radar isn't mistaken for dry weather.

In the settings file it is `weather_radar` under `[integrations]`.

## Source down or just quiet

An empty map or packet list can mean the station can't hear anything, or that nobody is talking. The station tells them apart:

- Each **source** (the station radio, each MQTT broker, each CoreScope server) is **Live**, **Connected, quiet** (up, but nothing heard for 15 minutes), **Unreachable** (with when it was last healthy and the last error), **Connecting** (the first try after start-up) or **Cut (dark)**.
- Each **observer** on the Observers page is **Live**, **Quiet** (its feed is up and nothing points at a fault), **Not reporting** (its broker is fine and other observers on it report, but this one stopped, or its status topic said it went offline), or **Source down** (the broker, server or radio it comes through can't be reached). Each shows when it was last healthy. MQTT status messages from an observer count as a sign of life even with no packets.
- The live map's key has a **Sources** list that opens by itself when something is down or the mesh has gone quiet, and an empty packet list says which of the two it is. The same data is at `/api/sources`.

## SOS alarm, team status and Go dark

### SOS alarm

When the station hears an SOS from the NOTORYX phone apps, on any channel it has the key for or as a direct message to the station radio, every open dashboard page and the kiosk screen show a full screen alarm with the sender, their position if the message had one, and the time. It also goes to your alert channels (Discord, ntfy, webhook) at the highest priority.

- The alarm stays until an operator or admin presses **Acknowledge**. Who acknowledged it and when is saved, with an optional note, and listed under **SOS alarms** on the Field work page. Viewers can shrink the alarm to a bar but can't acknowledge it.
- The phone apps repeat an SOS every few minutes. Repeats from the same sender update the one alarm; they don't stack. After it is acknowledged, repeats stay quiet for 30 minutes after the last one. An SOS after a longer gap, or after the sender sent an all clear, is a new alarm.
- An **all clear** from the sender is shown on the alarm, but it still waits for an acknowledgement.
- A **Need help** check-in raises the same alarm.
- Acknowledging doesn't send anything to the sender. A sender's name is whatever their radio says it is, so confirm who it is by voice or message.
- The station can only alarm on what it hears: it needs the channel key, or the message must be sent straight to the station radio.

### Team status

**Field work → Team status** shows each team member's latest check-in and when it arrived: I'm OK, At camp, Delayed, Heading back, Need help or SOS, with battery and position when the message carried them. Check-ins from people who are not in a team are listed below for a day.

Pick a **check-in interval** for a team (15 minutes to 24 hours) to be warned when someone is overdue. The clock for each member starts when you set the interval or at their last check-in, whichever is later. An overdue member is marked on the board and raises an alert; the alert clears when they check in.

### Go dark

**Station → Go dark** (admins only) is one switch for when the station must stay quiet.

- **Stops transmitting:** messages, field reports, fleet checks, clock sync, bulk settings, traces, route finding and radio sharing.
- **Cuts every outgoing connection:** alerts, MQTT, Home Assistant, PostgreSQL, meshmayhem.org sharing, linked stations, the public map, map and elevation downloads, weather radar, and update checks.
- **Keeps working:** receiving, storing packets, and the dashboard on your own network.
- It stays set through a restart or a power cut, until an admin presses **Go live**. A banner on every page says the station is dark.
- **An SOS while dark** still raises the alarm on screen. It is not sent to Discord, ntfy or a webhook. If nobody has acknowledged it when you go live, it is sent then, marked as held back.
- **Add-ons:** Meshtastic direct messages and remote admin are refused. The Reticulum add-on stops completely, including local-network discovery, and starts again on Go live. Messages still on their way are marked not delivered.
- **What it can't stop:** things a radio's own firmware sends by itself, such as the acknowledgement of a direct message, or a Meshtastic radio passing on packets. For full radio silence, power the radio off.

## Reticulum

The optional Reticulum add-on (`pip install ./addons/reticulum`) gives the station a Reticulum address and LXMF direct messages. It is off until an admin opens **Messages → Reticulum → Settings** and turns it on.

- **How it connects:** **Find peers on the local network** discovers other Reticulum programs on the same Wi-Fi or Ethernet. **Hubs** are `host:port` Reticulum servers to connect to over the internet. To use radios such as an RNode, point `config_dir` under `[addons.reticulum]` in the settings file at a Reticulum config folder; the station then uses it as it is.
- **The station's address** is shown on the tab. Give it to people so they can message the station, or press **Announce** so peers list it by name. The station also announces every 30 minutes.
- **The first start takes a while:** Reticulum makes a one-time proof-of-work stamp for a new address before other peers can find it. On a slow computer that can take a few minutes. The tab says so until it's ready, and the stamp is kept.
- **Sending:** pick a peer, or paste an address into **New message**. If the station doesn't know a way to that address yet, it asks the network for one for up to 30 seconds before it gives up.
- **What leaves the station** while it's on: the station's address, public key and name in announces, and the messages you send, encrypted end to end. It is listed on the Station page.

## Batteries and clocks

**My fleet** shows an outlook for every repeater's battery, worked out from its voltage history:

- **About N h left** or **N days left**: the battery is draining, and this is when it runs out at the current rate.
- **Recharges daily**: a solar repeater that climbs back every day and holds through the night.
- **Nights getting lower**: it still recharges, but each night ends lower than the last. The time shown is when it stops making it through the night.
- **Not recharging**: it used to climb every day and has not for two days. Check the panel, its cable and the charge controller.
- **Learning**: a forecast needs about a day of readings.

Under each outlook the panel says how many readings it is based on and over how long, so you can tell a forecast built on two days of data from one built on two weeks.

An alert goes out when a forecast drops under **Warn before a battery runs out** (48 hours unless you change it in **Settings → Fleet**), and when a solar repeater stops recharging. Pick the battery type for each repeater in its panel on My fleet: Li-ion or LiPo, LiFePO4, or something else (no forecast).

Forecasts come from voltage alone, so treat them as early warnings and not as a fuel gauge. Cold weather and heavy traffic drain a battery faster, and a LiFePO4 cell holds nearly the same voltage for most of its charge, so its forecast is rougher.

**Clocks.** Every advert carries the sender's own time. The station compares it with its own clock when it hears the advert, which costs no airtime, and shows repeaters whose clock is off. Other nodes can ignore adverts and messages from a repeater with a wrong clock. For a repeater you own, **Sync clock** is always in its panel once its admin password is saved. It logs in and sends `clock sync`. Repeaters refuse to move a clock backwards, so one that runs ahead has to be set from its own admin screen. If nearly every repeater looks wrong, check the date and time on the station computer.

## Linked stations

Stations run by different people can pool what they know about repeaters. A repeater your station can't reach shows up with the reading from a station that can, and everyone gets one list of every repeater with its battery, outlook and clock.

1. On one station, open **Linked stations** and choose **Create a group**. It shows a group code.
2. Give the code to the people who run the other stations. They open **Linked stations**, paste it under **Join a group** and choose **Join**.
3. Each station sends a summary of its fleet every 15 minutes and reads the others' every 5.

What is shared: repeater names and keys, battery, forecast, clock, firmware and check times. Never shared: admin passwords, channel keys, positions, notes or messages. The summary is encrypted on your computer with a key made from the group code, so the relay that passes it along (stats.meshmayhem.org unless you change `relay_url`) can't read it and can't tell who is in a group. Anyone who has the code can read the group's summaries and add their own, so share it only with people you trust. Each station also makes its own private key, kept on your computer, and the relay only lets the station holding that key change or remove its summary, so one member can't overwrite another's. A group holds up to 12 stations. A station that stops sending drops out after 2 days. **Leave group** removes your summary and forgets the code.

## Observer messages over MQTT

The station reads JSON messages with the raw packet in `raw` (or `hex`, `payload`, `data`, `packet`), and optional `SNR`, `RSSI`, `origin` and `origin_id`. Plain hex message bodies work too. Messages marked `"direction": "tx"` are skipped. The default topic filter is `meshcore/+/+/packets`.
