"""Wann nach dem Start von Home Assistant gelesen wird."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components import hausbuch
from homeassistant.util import dt as dt_util


def setup(
    monkeypatch: pytest.MonkeyPatch,
    *,
    age: float,
    book: Any,
    other_version: bool,
    early: str | None = None,
) -> tuple[MagicMock, list[tuple[float, Callable[..., None]]], list[Any]]:
    """Einrichten und so tun, als wäre HA gerade fertig gestartet."""
    runner = MagicMock()
    runner.schedule.return_value = (1, 3, 0)
    runner.is_overdue.return_value = False
    runner.speaks_other_language.return_value = False
    runner.running = False
    runner.reread_reason.return_value = "version" if other_version else early
    delayed: list[tuple[float, Callable[..., None]]] = []
    unload: list[Any] = []
    cancel = MagicMock()

    def call_later(_hass: Any, wait: float, job: Callable[..., None]) -> Any:
        delayed.append((wait, job))
        return cancel

    monkeypatch.setattr(
        hausbuch, "HausbuchStore", lambda _h: MagicMock(async_load=AsyncMock(return_value=book))
    )
    monkeypatch.setattr(hausbuch, "Runner", lambda *_a: runner)
    monkeypatch.setattr(hausbuch.panel, "async_register_panel", AsyncMock())
    monkeypatch.setattr(hausbuch, "async_track_time_change", MagicMock())
    monkeypatch.setattr(hausbuch, "async_call_later", call_later)
    monkeypatch.setattr(hausbuch, "async_at_started", lambda hass, job: job(hass))
    hass = MagicMock()
    changed = dt_util.utcnow() - timedelta(seconds=age)
    hass.states.async_all.return_value = [SimpleNamespace(last_changed=changed)]
    entry = MagicMock()
    entry.async_on_unload = unload.append
    asyncio.run(hausbuch.async_setup_entry(hass, entry))
    assert not delayed or cancel in unload
    return runner, delayed, unload


def test_first_book_soon_after_the_start_is_read_again(monkeypatch: pytest.MonkeyPatch) -> None:
    runner, delayed, _ = setup(monkeypatch, age=30, book=None, other_version=False, early="early")
    runner.start.assert_called_once_with()
    assert 800 < delayed[0][0] < 900
    delayed[0][1]()
    assert runner.start.call_count == 2


def test_first_book_on_a_running_system_is_read_once(monkeypatch: pytest.MonkeyPatch) -> None:
    runner, delayed, _ = setup(monkeypatch, age=90000, book=None, other_version=False)
    runner.start.assert_called_once_with()
    assert not delayed


def test_after_an_update_it_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    runner, delayed, _ = setup(monkeypatch, age=30, book={"x": 1}, other_version=True)
    runner.start.assert_not_called()
    delayed[0][1]()
    runner.start.assert_called_once_with(ai=False)


def test_without_an_update_nothing_happens(monkeypatch: pytest.MonkeyPatch) -> None:
    runner, delayed, _ = setup(monkeypatch, age=30, book={"x": 1}, other_version=False)
    delayed[0][1]()
    runner.start.assert_not_called()


def test_it_waits_for_a_running_scan(monkeypatch: pytest.MonkeyPatch) -> None:
    runner, delayed, _ = setup(monkeypatch, age=30, book={"x": 1}, other_version=True)
    runner.running = True
    delayed[0][1]()
    runner.start.assert_not_called()
    assert delayed[1][0] == 60
    runner.running = False
    delayed[1][1]()
    runner.start.assert_called_once_with(ai=False)
