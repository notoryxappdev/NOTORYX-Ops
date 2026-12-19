"""Starts and stops the Reticulum worker process and passes JSON lines both ways."""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)


class WorkerRunner:
    """One worker process at a time. ``on_event`` gets every line the worker prints, and
    ``{"ev": "exit", "code"}`` when it ends, whatever the reason."""

    def __init__(self, on_event: Callable[[dict[str, Any]], None]):
        self.on_event = on_event
        self.proc: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task | None = None

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    async def start(self, first: dict[str, Any]) -> None:
        if self.running:
            return
        self.proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "notoryx_ops_reticulum.worker",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=None,
            limit=1 << 20,
        )
        self._reader = asyncio.ensure_future(self._read(self.proc))
        await self.send(first)

    async def send(self, cmd: dict[str, Any]) -> None:
        if not self.running or self.proc.stdin is None:
            raise RuntimeError("Reticulum isn't running.")
        self.proc.stdin.write((json.dumps(cmd) + "\n").encode())
        await self.proc.stdin.drain()

    async def stop(self) -> None:
        proc, self.proc = self.proc, None
        reader, self._reader = self._reader, None
        if proc is not None and proc.returncode is None:
            try:
                if proc.stdin is not None:
                    proc.stdin.write(b'{"op": "stop"}\n')
                    await proc.stdin.drain()
                await asyncio.wait_for(proc.wait(), 5)
            except (asyncio.TimeoutError, ConnectionError, OSError):
                proc.kill()
                await proc.wait()
        if reader is not None:
            # Its "exit" event is handled now, while the caller still knows this stop was meant,
            # never later, after a new worker has started.
            try:
                await asyncio.wait_for(reader, 5)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass

    async def _read(self, proc: asyncio.subprocess.Process) -> None:
        assert proc.stdout is not None
        while True:
            line = await proc.stdout.readline()
            if not line:
                break
            try:
                event = json.loads(line)
            except ValueError:
                continue
            try:
                self.on_event(event)
            except Exception:  # noqa: BLE001 - one bad event must not stop the reader
                log.exception("couldn't handle a Reticulum event")
        code = await proc.wait()
        self.on_event({"ev": "exit", "code": code})
