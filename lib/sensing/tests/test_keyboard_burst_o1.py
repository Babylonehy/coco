"""Tests verifying O(1) JPEG encoding during multi-keystroke typing bursts."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from sensing.event_state import SensingStateMachine
from sensing.exclusions import AppExclusionFilter
from sensing.screen import Screen


def _make_frame(seed: int) -> SimpleNamespace:
    return SimpleNamespace(
        width=16,
        height=16,
        rgb=bytes([seed % 256, (seed * 3) % 256, (seed * 7) % 256]) * (16 * 16),
    )


def _make_screen(tmp_path, *, keyboard_timeout: float = 2.0) -> tuple[Screen, list[str]]:
    screen = Screen.__new__(Screen)
    screen.screens_dir = str(tmp_path)
    screen.observer_enabled = True
    screen.update_queue = asyncio.Queue()
    screen._frame_lock = asyncio.Lock()
    screen._key_activity_lock = asyncio.Lock()
    screen._frames = {1: _make_frame(0)}
    screen._frame_timestamps = {1: "100.00000"}
    screen._mons = [{"left": 0, "top": 0, "width": 1000, "height": 800}]
    screen._guard = set()
    screen._exclusion_filter = AppExclusionFilter()
    screen._activity_monitor = SimpleNamespace(
        paused=False, reason=None, note_activity=lambda: False
    )
    screen._state_machine = SensingStateMachine(keyboard_timeout=keyboard_timeout)
    screen._last_active_click_time = 0.0
    screen._idle_triggered = False

    saved_paths: list[str] = []
    orig_encode = Screen._encode_and_write_frame

    async def run_inline(func, *args, **kwargs):
        res = func(*args, **kwargs)
        if func is orig_encode:
            saved_paths.append(args[1])
        return res

    screen._run_in_thread = run_inline
    return screen, saved_paths


@pytest.mark.asyncio
async def test_multi_keystroke_burst_encodes_only_first_and_final_on_timeout(tmp_path):
    screen, saved_paths = _make_screen(tmp_path, keyboard_timeout=2.0)

    # Simulate a 20-keystroke typing burst within 2 seconds
    for i in range(20):
        screen._frames[1] = _make_frame(i + 1)
        screen._frame_timestamps[1] = f"{100.0 + i * 0.05:.5f}"
        await screen._handle_key_event(
            f"'{chr(97 + (i % 26))}'",
            "press",
            cursor_pos=(100, 100),
            now=100.0 + i * 0.05,
        )

    # During the entire 20-keystroke burst: ONLY 1 JPEG (_first.jpg) was encoded!
    assert len(saved_paths) == 1
    assert saved_paths[0].endswith("_first.jpg")
    assert not any("_intermediate" in p for p in saved_paths)

    # Before timeout expires, nothing else is flushed
    assert await screen._check_keyboard_timeout(now=101.5) is None
    assert len(saved_paths) == 1

    # After timeout expires, _final.jpg is encoded ONCE
    final_path = await screen._check_keyboard_timeout(now=105.0)
    assert final_path is not None
    assert final_path.endswith("_final.jpg")
    assert len(saved_paths) == 2

    # Subsequent timeout check is a no-op
    assert await screen._check_keyboard_timeout(now=110.0) is None
    assert len(saved_paths) == 2

    # Only 2 JPEG files exist on disk (no intermediate churn)
    disk_files = sorted(p.name for p in tmp_path.iterdir())
    assert len(disk_files) == 2
    assert any(name.endswith("_first.jpg") for name in disk_files)
    assert any(name.endswith("_final.jpg") for name in disk_files)
    assert not any("_intermediate" in name for name in disk_files)


@pytest.mark.asyncio
async def test_keyboard_burst_rollover_flushes_previous_final_once(tmp_path):
    screen, saved_paths = _make_screen(tmp_path, keyboard_timeout=1.0)

    # Burst 1: 5 keystrokes at t=10.0..10.4
    for i in range(5):
        screen._frames[1] = _make_frame(i)
        screen._frame_timestamps[1] = f"{10.0 + i * 0.1:.5f}"
        await screen._handle_key_event(
            f"'{chr(97 + i)}'",
            "press",
            cursor_pos=(100, 100),
            now=10.0 + i * 0.1,
        )
    assert len(saved_paths) == 1

    # Burst 2 starts at t=15.0 (past timeout) -> rolls over burst 1 (_final.jpg) and starts burst 2 (_first.jpg)
    screen._frames[1] = _make_frame(99)
    screen._frame_timestamps[1] = "15.00000"
    await screen._handle_key_event("'z'", "press", cursor_pos=(100, 100), now=15.0)

    assert len(saved_paths) == 3
    assert saved_paths[0].endswith("_first.jpg")
    assert saved_paths[1].endswith("_final.jpg")
    assert saved_paths[2].endswith("_first.jpg")


@pytest.mark.asyncio
async def test_keyboard_burst_shutdown_flush_encodes_final_once(tmp_path):
    screen, saved_paths = _make_screen(tmp_path, keyboard_timeout=5.0)

    for i in range(10):
        screen._frames[1] = _make_frame(i)
        screen._frame_timestamps[1] = f"{50.0 + i * 0.1:.5f}"
        await screen._handle_key_event(
            f"'{i}'",
            "press",
            cursor_pos=(100, 100),
            now=50.0 + i * 0.1,
        )
    assert len(saved_paths) == 1

    final_path = await screen._flush_keyboard_session()
    assert final_path is not None
    assert final_path.endswith("_final.jpg")
    assert len(saved_paths) == 2
