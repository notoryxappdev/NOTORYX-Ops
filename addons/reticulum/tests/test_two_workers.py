"""Two real Reticulum workers on this computer, linked over TCP: announce, send, delivery proof."""

import asyncio
import socket

import pytest

pytest.importorskip("RNS")
pytest.importorskip("LXMF")

from notoryx_ops_reticulum.runner import WorkerRunner  # noqa: E402

CONFIG = """[reticulum]
  enable_transport = False
  share_instance = No
  panic_on_interface_error = No
[logging]
  loglevel = 2
[stamps]
  # Cheap proof-of-work so the test is quick. Real stations keep Reticulum's defaults.
  destination_cost = 6
  destination_value = 8
  pr_cost = 6
  pr_value = 8
[interfaces]
  [[Test link]]
{iface}
"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Side:
    def __init__(self):
        self.events: list[dict] = []
        self.changed = asyncio.Event()
        self.runner = WorkerRunner(self.on_event)

    def on_event(self, ev):
        self.events.append(ev)
        self.changed.set()

    async def wait(self, check, timeout=60):
        async def loop():
            while True:
                for ev in self.events:
                    if check(ev):
                        return ev
                self.changed.clear()
                await self.changed.wait()

        try:
            return await asyncio.wait_for(loop(), timeout)
        except asyncio.TimeoutError:
            raise AssertionError(f"timed out; events so far: {self.events[-8:]}") from None


async def test_two_stations_exchange_a_message_with_delivery_proof(tmp_path):
    port = free_port()
    a, b = Side(), Side()
    for name, side, iface in (
        ("a", a, f"    type = TCPServerInterface\n    enabled = yes\n    listen_ip = 127.0.0.1\n    listen_port = {port}"),
        ("b", b, f"    type = TCPClientInterface\n    enabled = yes\n    target_host = 127.0.0.1\n    target_port = {port}"),
    ):
        (tmp_path / name / "config").mkdir(parents=True)
        (tmp_path / name / "config" / "config").write_text(CONFIG.format(iface=iface))
        await side.runner.start({"op": "start", "configdir": str(tmp_path / name / "config"),
                                 "storagedir": str(tmp_path / name / "storage"), "name": f"Station {name.upper()}",
                                 "interfaces": None})
    try:
        ready_a = await a.wait(lambda e: e["ev"] == "ready")
        await b.wait(lambda e: e["ev"] == "ready")
        for _ in range(40):  # B's first connection can be refused while A's server starts; it retries
            b.events = [e for e in b.events if e["ev"] != "status"]
            await b.runner.send({"op": "status"})
            st = await b.wait(lambda e: e["ev"] == "status")
            if all(i["online"] for i in st["interfaces"]) and st["interfaces"][0]["rx_bytes"] > 0:
                break
            await asyncio.sleep(0.5)
        await a.runner.send({"op": "announce"})
        heard = await b.wait(lambda e: e["ev"] == "peer" and e["hash"] == ready_a["address"])
        assert heard["name"] == "Station A" and heard["hops"] == 1

        await b.runner.send({"op": "send", "id": "7", "dest": ready_a["address"], "text": "hello from B"})
        done = await b.wait(lambda e: e["ev"] == "delivery" and e["id"] == "7" and e["state"] in ("delivered", "failed"))
        assert done["state"] == "delivered", done
        got = await a.wait(lambda e: e["ev"] == "message")
        assert got["text"] == "hello from B" and len(got["hash"]) == 64
        assert got["from"] == (await b.wait(lambda e: e["ev"] == "ready"))["address"]
    finally:
        await a.runner.stop()
        await b.runner.stop()
    assert {"ev": "exit", "code": 0} in a.events


async def test_stop_hands_over_the_exit_before_returning(tmp_path):
    side = Side()
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "config").write_text("[reticulum]\n  share_instance = No\n[interfaces]\n")
    await side.runner.start({"op": "start", "configdir": str(tmp_path / "config"), "storagedir": str(tmp_path / "s"),
                             "name": "Solo", "interfaces": None})
    await side.wait(lambda e: e["ev"] == "ready")
    await side.runner.stop()
    assert side.events[-1] == {"ev": "exit", "code": 0} and not side.runner.running
