"""The Reticulum worker: RNS and LXMF in their own process, spoken to over JSON lines.

Reticulum keeps process-wide state and can't be stopped and started again in one process. Running
it here means the station can stop it completely on Go dark (nothing at all is sent, not even
local-network discovery), start it again on Go live, and restart it after a settings change.

stdin  {"op": "start", "configdir", "storagedir", "name", "interfaces": {"local": bool, "tcp": ["host:port"]} | null}
       {"op": "announce"} {"op": "status"} {"op": "send", "id", "dest", "text"} {"op": "stop"}
stdout {"ev": "ready", "address", "name"}   {"ev": "peer", "hash", "name", "hops"}
       {"ev": "message", "hash", "from", "name", "text", "ts", "rssi", "snr"}
       {"ev": "delivery", "id", "state": "finding_path|sent|delivered|failed", "reason"}
       {"ev": "status", "interfaces": [...], "stamped"} {"ev": "error", "code", "message"}

stdout carries protocol lines only; anything Reticulum prints goes to stderr.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time

_out = sys.stdout
sys.stdout = sys.stderr
_lock = threading.Lock()


def emit(event: dict) -> None:
    with _lock:
        _out.write(json.dumps(event) + "\n")
        _out.flush()


def config_text(interfaces: dict) -> str:
    """A Reticulum config with only the interfaces the station's settings ask for."""
    lines = [
        "[reticulum]",
        "  enable_transport = False",
        "  share_instance = No",          # never join or serve another program's Reticulum instance
        "  panic_on_interface_error = No",
        "",
        "[logging]",
        "  loglevel = 2",
        "",
        "[interfaces]",
    ]
    if interfaces.get("local"):
        lines += ["  [[Local network]]", "    type = AutoInterface", "    enabled = yes", ""]
    for hub in interfaces.get("tcp") or []:
        host, _, port = hub.rpartition(":")
        lines += [f"  [[Hub {hub}]]", "    type = TCPClientInterface", "    enabled = yes",
                  f"    target_host = {host}", f"    target_port = {int(port)}", ""]
    return "\n".join(lines) + "\n"


class Worker:
    PATH_WAIT_S = 30
    PATH_ASK_EVERY_S = 5

    def __init__(self, rns, lxmf):
        self.RNS = rns
        self.LXMF = lxmf
        self.router = None
        self.local = None
        self.names: dict[bytes, str] = {}

    # ---- lifecycle ------------------------------------------------------------------
    def start(self, configdir: str, storagedir: str, name: str, interfaces: dict | None, loglevel: int | None = None) -> None:
        RNS, LXMF = self.RNS, self.LXMF
        os.makedirs(configdir, exist_ok=True)
        os.makedirs(storagedir, exist_ok=True)
        if interfaces is not None:  # None: an admin's own Reticulum config folder, left as it is
            with open(os.path.join(configdir, "config"), "w", encoding="utf-8") as f:
                f.write(config_text(interfaces))
        RNS.Reticulum(configdir=configdir, loglevel=RNS.LOG_WARNING if loglevel is None else int(loglevel))
        identity_path = os.path.join(storagedir, "identity")
        if os.path.isfile(identity_path):
            identity = RNS.Identity.from_file(identity_path)
        else:
            identity = RNS.Identity()
            identity.to_file(identity_path)
        self.router = LXMF.LXMRouter(identity=identity, storagepath=storagedir)
        self.local = self.router.register_delivery_identity(identity, display_name=name)
        self.router.register_delivery_callback(self.on_message)
        RNS.Transport.register_announce_handler(self)
        emit({"ev": "ready", "address": self.local.hash.hex(), "name": name})

    def announce(self) -> None:
        self.router.announce(self.local.hash)

    def status(self) -> None:
        out = []
        for i in list(self.RNS.Transport.interfaces):
            out.append({"name": getattr(i, "name", None) or str(i), "type": type(i).__name__,
                        "online": bool(getattr(i, "online", False)), "rx_bytes": getattr(i, "rxb", 0),
                        "tx_bytes": getattr(i, "txb", 0)})
        # A new identity's first announce waits for a proof-of-work stamp (made once, then kept).
        emit({"ev": "status", "interfaces": out, "stamped": getattr(self.local, "stamp", None) is not None})

    # ---- peers ----------------------------------------------------------------------
    aspect_filter = "lxmf.delivery"
    receive_path_responses = True  # a peer found by asking for its path counts too

    def received_announce(self, destination_hash, announced_identity, app_data):
        name = self.LXMF.display_name_from_app_data(app_data) or ""
        self.names[destination_hash] = name
        hops = self.RNS.Transport.hops_to(destination_hash)
        emit({"ev": "peer", "hash": destination_hash.hex(), "name": name,
              "hops": hops if hops != self.RNS.Transport.PATHFINDER_M else None})

    # ---- messages -------------------------------------------------------------------
    def on_message(self, message) -> None:
        source = message.source_hash
        emit({"ev": "message", "hash": (message.hash or b"").hex(), "from": source.hex(), "name": self.names.get(source, ""),
              "text": message.content_as_string() or "", "ts": message.timestamp or time.time(),
              "rssi": message.rssi, "snr": message.snr})

    def send(self, local_id: str, dest_hex: str, text: str) -> None:
        threading.Thread(target=self._send, args=(local_id, dest_hex, text), daemon=True).start()

    def _send(self, local_id: str, dest_hex: str, text: str) -> None:
        RNS, LXMF = self.RNS, self.LXMF
        dest_hash = bytes.fromhex(dest_hex)
        identity = RNS.Identity.recall(dest_hash)
        if identity is None:
            delivery(local_id, "finding_path")
            deadline = time.time() + self.PATH_WAIT_S
            asked = 0.0
            while identity is None and time.time() < deadline:
                if time.time() - asked >= self.PATH_ASK_EVERY_S:  # ask again: a link may only just have come up
                    RNS.Transport.request_path(dest_hash)
                    asked = time.time()
                time.sleep(0.5)
                identity = RNS.Identity.recall(dest_hash)
        if identity is None:
            delivery(local_id, "failed", "No path to that address. Ask them to announce, or check the interfaces.")
            return
        destination = RNS.Destination(identity, RNS.Destination.OUT, RNS.Destination.SINGLE, "lxmf", "delivery")
        message = LXMF.LXMessage(destination, self.local, text, "", desired_method=LXMF.LXMessage.DIRECT)
        message.register_delivery_callback(lambda _m: delivery(local_id, "delivered"))
        message.register_failed_callback(lambda _m: delivery(local_id, "failed", "No delivery proof came back."))
        self.router.handle_outbound(message)
        delivery(local_id, "sent")


def delivery(local_id: str, state: str, reason: str | None = None) -> None:
    emit({"ev": "delivery", "id": local_id, "state": state, "reason": reason})


def main() -> None:
    try:
        import LXMF
        import RNS
    except ImportError as exc:
        emit({"ev": "error", "code": "runtime_missing", "message": str(exc)})
        sys.exit(3)
    worker = Worker(RNS, LXMF)
    for line in sys.stdin:
        try:
            cmd = json.loads(line)
            op = cmd.get("op")
            if op == "start":
                worker.start(cmd["configdir"], cmd["storagedir"], cmd["name"], cmd.get("interfaces"), cmd.get("loglevel"))
            elif op == "announce":
                worker.announce()
            elif op == "status":
                worker.status()
            elif op == "send":
                worker.send(cmd["id"], cmd["dest"], cmd["text"])
            elif op == "stop":
                break
        except Exception as exc:  # noqa: BLE001 - report it, keep the worker alive
            emit({"ev": "error", "code": "command_failed", "message": str(exc)})
    os._exit(0)  # Reticulum's threads don't stop on their own


if __name__ == "__main__":
    main()
