import asyncio
import time
from types import SimpleNamespace

from fastapi.testclient import TestClient

from notoryx_ops import decoder
from notoryx_ops.config import Config
from notoryx_ops.dms import Messages
from notoryx_ops.ingest import Hub, Ingest
from notoryx_ops.radio import RadioLink
from notoryx_ops.server import create_app
from notoryx_ops.store import Store

ME = "a1" + "00" * 31
THEM = "b2" + "11" * 31


class FakeRadio:
    """Sends after a moment and reports the states a real radio link would."""

    def __init__(self, outcome="delivered"):
        self.outcome = outcome
        self.sent = []

    def info(self):
        return {"public_key": ME}

    async def send_dm(self, key, text, ts, progress):
        self.sent.append((key, text, ts))
        await asyncio.sleep(0.01)
        progress("sent", attempts=1, flood=0)
        await asyncio.sleep(0.05)
        if self.outcome == "error":
            raise RuntimeError("radio fell over")
        progress(self.outcome, **({"trip_ms": 1234} if self.outcome == "delivered" else {"error": "no receipt"}))


def setup(tmp_path, radio):
    store = Store(tmp_path / "ops.db")
    hub = Hub()
    ingest = Ingest(store, [], hub)
    return store, hub, ingest, Messages(store, hub, ingest, lambda: radio)


def dm_packet(path, payload_tail=b"\x01" * 18):
    return decoder.encode_packet(2, 0x02, path, bytes.fromhex(THEM[:2]) + bytes.fromhex(ME[:2]) + payload_tail)


async def test_send_moves_through_states_and_counts_echoes(tmp_path):
    radio = FakeRadio()
    store, hub, ingest, dms = setup(tmp_path, radio)
    events = hub.subscribe()
    row = dms.send(THEM, "hello there", by="pat")
    assert row["state"] == "sending" and row["direction"] == "out"
    await asyncio.sleep(0.03)  # sent: echoes are being watched for
    ingest.handle(dm_packet([b"\x10"]), "Station radio", "radio")
    ingest.handle(dm_packet([b"\x10", b"\x20"]), "North observer", "corescope:x")
    ingest.handle(dm_packet([b"\x30"], b"\x02" * 18), "Other", "radio")  # someone else's message later: another hash
    await asyncio.sleep(0.1)
    got = dms.get(row["id"])
    assert got["state"] == "delivered" and got["trip_ms"] == 1234
    assert got["relays"] == ["10", "20"] and got["observers"] == ["North observer", "Station radio"]
    assert got["packet_hash"] and got["hops"] == 2
    seen = []
    while not events.empty():
        e = events.get_nowait()
        if e["type"] == "dm":
            seen.append(e["dm"]["state"])
    assert seen[0] == "sending" and "sent" in seen and seen[-1] == "delivered"
    assert radio.sent[0][:2] == (THEM, "hello there")


async def test_failures_are_stored_with_the_reason(tmp_path):
    for outcome, reason in (("failed", "no receipt"), ("error", "radio fell over")):
        (tmp_path / outcome).mkdir()
        store, _, _, dms = setup(tmp_path / outcome, FakeRadio(outcome))
        row = dms.send(THEM, "anyone?")
        await asyncio.sleep(0.1)
        got = dms.get(row["id"])
        assert got["state"] == "failed" and reason in got["error"]


async def test_incoming_conversations_unread_and_duplicates(tmp_path):
    store, _, _, dms = setup(tmp_path, FakeRadio())
    store.upsert_node(THEM, "Trail Hiker", "companion", None, None, 0, time.time(), None)
    assert dms.on_incoming(THEM, "hi station", 1_800_000_000, 6.5, 2)["state"] == "received"
    assert dms.on_incoming(THEM, "hi station", 1_800_000_000, 6.5, 2) is None  # a retry of the same message
    dms.on_incoming("c3" * 6, "from a prefix only", None, None, None)
    convos = dms.conversations()
    assert {c["contact_key"] for c in convos} == {THEM, "c3" * 6}
    hiker = next(c for c in convos if c["contact_key"] == THEM)
    assert hiker["name"] == "Trail Hiker" and hiker["unread"] == 1
    assert dms.unread() == 2
    assert dms.mark_read(THEM.upper()) == 1 and dms.unread() == 1
    assert [m["text"] for m in dms.thread(THEM)] == ["hi station"]


def test_unfinished_sends_fail_after_a_restart(tmp_path):
    store, _, _, dms = setup(tmp_path, FakeRadio())
    store.ins("INSERT INTO dms(contact_key, direction, text, at, state) VALUES (?,?,?,?,?)", (THEM, "out", "x", 1.0, "sent"))
    store2 = Store(tmp_path / "ops.db")
    Messages(store2, Hub(), Ingest(store2, [], Hub()), lambda: None)
    assert store2.one("SELECT state FROM dms")["state"] == "failed"


# ---- the radio link's own retry loop, against a stand-in for the meshcore library --------------
class FakeMC:
    def __init__(self, ack_on_attempt=None):
        self.ack_on = ack_on_attempt
        self.handlers = []
        self.calls = []
        self.contacts = {THEM: {"public_key": THEM, "type": 1}}
        self.dispatcher = SimpleNamespace(subscribe=self._subscribe)
        self.commands = SimpleNamespace(send_msg=self._send_msg, reset_path=self._reset)

    def _subscribe(self, _type, fn):
        self.handlers.append(fn)
        return SimpleNamespace(unsubscribe=lambda: self.handlers.remove(fn))

    async def _reset(self, c):
        self.calls.append("reset")

    async def _send_msg(self, c, text, ts, attempt=0):
        from meshcore import EventType

        self.calls.append(attempt)
        code = bytes([attempt + 1]) * 4
        if attempt == self.ack_on:
            async def ack():
                await asyncio.sleep(0.01)
                for h in list(self.handlers):
                    h(SimpleNamespace(attributes={"code": code.hex()}, payload={"code": code.hex(), "trip_time": 777}))
            asyncio.get_running_loop().create_task(ack())
        return SimpleNamespace(type=EventType.MSG_SENT, payload={"type": 0, "expected_ack": code, "suggested_timeout": 1})

    def get_contact_by_key_prefix(self, p):
        return self.contacts.get(THEM) if THEM.startswith(p) else None

    async def ensure_contacts(self, follow=False):
        pass


def link(mc):
    cfg = Config(path=None, radio_transport="tcp")
    r = RadioLink(cfg, None)
    r.mc, r.state = mc, "connected"
    return r


async def test_radio_send_dm_delivers_on_a_retry(tmp_path, monkeypatch):
    import notoryx_ops.radio as radio_mod

    real_wait = asyncio.wait
    monkeypatch.setattr(radio_mod.asyncio, "wait", lambda fs, timeout: real_wait(fs, timeout=0.05))
    mc = FakeMC(ack_on_attempt=1)
    states = []
    await link(mc).send_dm(THEM, "hi", 1, lambda s, **kw: states.append((s, kw)))
    assert mc.calls == [0, 1]
    assert [s for s, _ in states] == ["sent", "sent", "delivered"] and states[-1][1]["trip_ms"] == 777


async def test_radio_send_dm_floods_the_last_try_then_fails(monkeypatch):
    import notoryx_ops.radio as radio_mod

    real_wait = asyncio.wait
    monkeypatch.setattr(radio_mod.asyncio, "wait", lambda fs, timeout: real_wait(fs, timeout=0.02))
    mc = FakeMC(ack_on_attempt=None)
    states = []
    await link(mc).send_dm(THEM, "hi", 1, lambda s, **kw: states.append(s))
    assert mc.calls == [0, 1, "reset", 2] and states[-1] == "failed"


async def test_repeater_command_replies_are_not_conversations():
    mc = FakeMC()
    mc.contacts[THEM]["type"] = 2
    got = []
    r = link(mc)
    r.on_dm = lambda *a: got.append(a)
    await r._dm_received({"pubkey_prefix": THEM[:12], "text": "OK", "path_len": 1})
    assert got == []
    mc.contacts[THEM]["type"] = 1
    await r._dm_received({"pubkey_prefix": THEM[:12], "text": "hey", "path_len": 255, "sender_timestamp": 5, "SNR": 4.0})
    assert got == [(THEM, "hey", 5, 4.0, None)]


# ---- the API in demo mode ---------------------------------------------------------------------
def test_dm_api_in_demo(tmp_path):
    cfg = Config(path=tmp_path / "c.toml", data_dir=tmp_path, demo=True, stagger_seconds=0)
    with TestClient(create_app(cfg)) as c:
        contacts = c.get("/api/dms-contacts").json()
        hiker = next(x for x in contacts if x["name"] == "Demo Hiker")
        assert all(x["node_type"] != "repeater" for x in contacts)
        r = c.post(f"/api/dms/{hiker['public_key']}", json={"text": "  hello hiker "})
        assert r.status_code == 200, r.text
        assert r.json()["text"] == "hello hiker" and r.json()["state"] == "sending"
        assert c.post(f"/api/dms/{hiker['public_key']}", json={"text": "again"}).status_code == 429
        assert c.post(f"/api/dms/{hiker['public_key']}", json={"text": "x" * 151}).status_code == 400
        assert c.post("/api/dms/nothex", json={"text": "hi"}).status_code == 400
        deadline = time.time() + 15
        while time.time() < deadline:
            msgs = c.get(f"/api/dms/{hiker['public_key']}").json()["messages"]
            if msgs[0]["state"] == "delivered" and len(msgs) > 1:
                break
            time.sleep(0.3)
        out, reply = msgs[0], msgs[1]
        assert out["state"] == "delivered" and out["observers"]
        assert reply["direction"] == "in"
        convos = c.get("/api/dms").json()
        assert convos["unread"] == 1 and convos["conversations"][0]["name"] == "Demo Hiker"
        assert c.post(f"/api/dms/{hiker['public_key']}/read").json()["unread"] == 0
