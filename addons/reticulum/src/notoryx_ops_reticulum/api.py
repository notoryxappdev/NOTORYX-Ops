"""HTTP API for the Reticulum add-on, served under /api/addons/reticulum."""

from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

MAX_TEXT = 2000  # characters; LXMF carries far more, but this is a chat


class SettingsIn(BaseModel):
    enabled: bool | None = None
    name: str | None = Field(default=None, min_length=1, max_length=32)
    local: bool | None = None
    tcp: list[str] | None = Field(default=None, max_length=8)


class DmIn(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_TEXT + 200)


def router(addon) -> APIRouter:
    from . import HASH, valid_hub

    r = APIRouter()
    need = addon.ctx.require

    def peer(raw: str) -> str:
        h = raw.strip().lower().strip("<>")
        if not HASH.match(h):
            raise HTTPException(400, "A Reticulum address is 32 hexadecimal characters.")
        return h

    def spend() -> None:
        now = time.time()
        addon.sent_times[:] = [t for t in addon.sent_times if now - t < 60]
        if len(addon.sent_times) >= 30:
            raise HTTPException(429, "That's 30 messages in a minute. Wait a moment.")
        addon.sent_times.append(now)

    @r.get("/status")
    async def status(request: Request):
        need(request, "viewer")
        return addon.status()

    @r.put("/settings")
    async def save_settings(body: SettingsIn, request: Request):
        """Turn Reticulum on or off, name the station, and pick how it reaches other peers."""
        need(request, "admin")
        if body.tcp is not None:
            hubs = [h.strip() for h in body.tcp if h.strip()]
            bad = [h for h in hubs if not valid_hub(h)]
            if bad:
                raise HTTPException(400, f"Write each hub as host:port, like rns.example.net:4242 (not {bad[0]!r}).")
            addon.settings["tcp"] = hubs
        if body.name is not None:
            name = " ".join(body.name.split())
            if not name:
                raise HTTPException(400, "Give the station a name.")
            addon.settings["name"] = name
        if body.local is not None:
            addon.settings["local"] = body.local
        if body.enabled is not None:
            addon.settings["enabled"] = body.enabled
        addon.ctx.save_settings()
        addon.station.store.audit("reticulum_settings", {k: v for k, v in body.model_dump().items() if v is not None})
        await addon.restart()
        return addon.status()

    @r.post("/announce")
    async def announce(request: Request):
        """Tell peers on the network that this station is here (they then list it)."""
        need(request, "operator")
        try:
            await addon.announce()
        except RuntimeError as exc:
            raise HTTPException(503, str(exc)) from exc
        return {"announced": True}

    @r.get("/peers")
    async def peers(request: Request):
        need(request, "viewer")
        return addon.peers()

    @r.get("/dms")
    async def dms(request: Request):
        need(request, "viewer")
        return {"conversations": addon.conversations(), "unread": addon.unread(), "status": addon.status()}

    @r.get("/dms/{address}")
    async def dm_thread(address: str, request: Request):
        need(request, "viewer")
        h = peer(address)
        return {"messages": addon.thread(h), "peer": addon.peer(h) or {"hash": h, "name": None}}

    @r.post("/dms/{address}/read")
    async def dm_read(address: str, request: Request):
        need(request, "viewer")
        addon.mark_read(peer(address))
        return {"ok": True}

    @r.post("/dms/{address}")
    async def dm_send(address: str, body: DmIn, request: Request):
        """Send an LXMF message. Its state follows the recipient's delivery proof."""
        need(request, "operator")
        h = peer(address)
        text = body.text.strip()
        if not text:
            raise HTTPException(400, "Type a message first.")
        if len(text) > MAX_TEXT:
            raise HTTPException(400, f"Keep it under {MAX_TEXT} characters.")
        if h == addon.address:
            raise HTTPException(400, "That's the station's own address.")
        spend()
        try:
            dm = await addon.send(h, text)
        except RuntimeError as exc:
            addon.sent_times.pop()
            raise HTTPException(503, str(exc)) from exc
        addon.station.store.audit("reticulum_dm", {"to": h, "length": len(text)})
        return dm

    return r
