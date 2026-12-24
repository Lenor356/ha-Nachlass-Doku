"""Nur für Tests: misst, wie lange die Ereignisschleife am Stück blockiert ist."""

from __future__ import annotations

import asyncio
import gc
import sys
import threading
import time
import traceback
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.components.ai_task.const import DATA_COMPONENT
from homeassistant.core import Event, HomeAssistant, callback

_REPORT_AFTER = 0.05


class Probe:
    """Herzschlag in der Schleife, ein Wächter-Thread hält fest, wo sie hängt."""

    def __init__(self) -> None:
        self.beat = time.perf_counter()
        self.longest = 0.0
        self.stacks: list[str] = []
        self.actions: list[str] = []
        self.thread_id = threading.get_ident()
        self.collections: list[str] = []
        self._collecting = 0.0
        gc.callbacks.append(self.collected)

    def collected(self, phase: str, info: dict[str, int]) -> None:
        """Die Speicherbereinigung hält alle Threads an, deshalb getrennt messen."""
        if phase == "start":
            self._collecting = time.perf_counter()
        elif (used := (time.perf_counter() - self._collecting) * 1000) > 20:
            self.collections.append(f"gen{info['generation']}: {used:.0f} ms")

    async def run(self) -> None:
        """Alle fünf Millisekunden melden."""
        while True:
            before = time.perf_counter()
            await asyncio.sleep(0.005)
            self.beat = time.perf_counter()
            self.longest = max(self.longest, self.beat - before - 0.005)

    def watch(self) -> None:
        """Aufrufstapel der Schleife sichern, solange sie nicht antwortet."""
        reported = 0.0
        while True:
            time.sleep(0.01)
            if time.perf_counter() - self.beat > _REPORT_AFTER and self.beat != reported:
                reported = self.beat
                frame = sys._current_frames().get(self.thread_id)
                if frame is not None:
                    self.stacks.append("".join(traceback.format_stack(frame)[-4:]))


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    """Messung starten."""
    probe = Probe()
    hass.async_create_background_task(probe.run(), "hb_probe")
    threading.Thread(target=probe.watch, daemon=True).start()

    @callback
    def called(event: Event) -> None:
        probe.actions.append(f"{event.data['domain']}.{event.data['service']}")

    hass.bus.async_listen("call_service", called)

    @websocket_api.websocket_command(
        {vol.Required("type"): "hb_probe/read", vol.Optional("reset", default=False): bool}
    )
    @callback
    def read(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
        connection.send_result(
            msg["id"],
            {
                "longest_ms": round(probe.longest * 1000, 1),
                "stacks": probe.stacks[-5:],
                "gc": probe.collections[-10:],
                "actions": probe.actions,
            },
        )
        if msg["reset"]:
            probe.longest, probe.stacks, probe.actions, probe.collections = 0.0, [], [], []

    @websocket_api.websocket_command({vol.Required("type"): "hb_probe/prompts"})
    @callback
    def prompts(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
        connection.send_result(msg["id"], hass.data.get("hb_probe_prompts", []))

    @websocket_api.websocket_command({vol.Required("type"): "hb_probe/hang", "on": bool})
    @callback
    def hang(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
        hass.data["hb_probe_hang"] = msg["on"]
        connection.send_result(msg["id"])

    websocket_api.async_register_command(hass, hang)
    websocket_api.async_register_command(hass, read)
    websocket_api.async_register_command(hass, prompts)
    from .ai_task import FakeAI

    await hass.data[DATA_COMPONENT].async_add_entities([FakeAI()])
    return True
