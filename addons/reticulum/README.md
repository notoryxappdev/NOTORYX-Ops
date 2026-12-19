# NOTORYX Ops: Reticulum add-on

Gives the station a [Reticulum](https://reticulum.network) address and **LXMF direct messages**, on the Messages page beside MeshCore and Meshtastic.

- **Peers:** every LXMF address the station hears announce itself, with its name and how many hops away it is.
- **Direct messages with proof of delivery:** *finding a path*, *sent*, then *delivered* when the recipient's signed delivery proof comes back, or *not delivered* with the reason. Messages are end-to-end encrypted by Reticulum.
- **Announce** on demand, and every 30 minutes while it runs.
- **Go dark** stops Reticulum completely, including local-network discovery. **Go live** starts it again.
- Check-ins and SOS messages that arrive over Reticulum reach the station's SOS alarm and status board, as they do from the other meshes.

It is **off until an admin turns it on** (Messages › Reticulum). Once it's on, the station's Station page lists what it sends under "What leaves this station".

## How it connects

- **Local network** (on by default once enabled): finds other Reticulum programs on the same Wi-Fi or Ethernet through IPv6 multicast.
- **Hubs:** up to 8 `host:port` TCP connections to Reticulum hubs you choose.
- **Your own Reticulum config** (advanced): set `config_dir` under `[addons.reticulum]` in the station's config file to a Reticulum config folder. The station then uses that folder as it is, including any RNode or other radio interfaces you have set up there.

The station never joins or serves another program's shared Reticulum instance. Reticulum runs in its own worker process, so it can be stopped completely and started again.

## Install

```bash
pip install ./addons/reticulum
```

This pulls in `rns` and `lxmf` from PyPI. Restart the station, then turn it on under Messages › Reticulum.

## Licence

This add-on's own code is MIT, like NOTORYX Ops. It installs Reticulum (`rns`) and LXMF (`lxmf`), which are under the **Reticulum License**: MIT terms plus two conditions on use. Read that licence before you install them. It ships inside both packages.

Written from scratch against Reticulum's and LXMF's public Python API; no code from other programs is copied.

**Not yet tested between two real stations.** The tests cover the station side with a stand-in worker, and one test runs two real Reticulum workers against each other over TCP on this computer.
