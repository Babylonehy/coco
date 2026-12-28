"""Tests for the pause/resume state machine and true pause wiring."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from sensing import sensing_server
from sensing.event_state import PauseReason, SensingStateMachine
from sensing.exclusions import AppExclusionFilter
from sensing.native_accel import FrameDiffer
from sensing.screen import Screen
from sensing.streamer import Streamer


def test_state_machine_manual_pause_not_woken_by_stray_input():
    sm = SensingStateMachine(keyboard_timeout=2.0)
    assert sm.is_paused is False
    assert sm.pause_reason is None

    # Enter explicit Sleep / manual pause
    sm.pause(reason=PauseReason.SLEEP.value)
    assert sm.is_paused is True
    assert sm.is_manually_paused is True
    assert sm.pause_reason == "sleep"

    # Stray user input must NOT wake an explicit manual/Sleep pause
    assert sm.note_user_activity() is True
    assert sm.is_paused is True
    assert sm.is_manually_paused is True

    # Key presses while paused are ignored
    directive = sm.on_key_press(
        step="key_press('a')",
        frame=object(),
        timestamp="1.0",
        monitor=None,
        monitor_index=1,
        now=1.0,
    )
    assert directive.kind == "ignore"

    # Explicit resume transitions cleanly back to active
    assert sm.resume() is True
    assert sm.is_paused is False
    assert sm.pause_reason is None
    assert sm.resume() is False  # idempotent


def test_state_machine_idle_pause_wakes_on_user_input():
    sm = SensingStateMachine(keyboard_timeout=2.0)
    sm.sync_activity_pause(True, PauseReason.USER_IDLE.value)
    assert sm.is_paused is True
    assert sm.is_manually_paused is False
    assert sm.pause_reason == "user_idle"

    # First user input wakes idle pause (returns True so wake-up event is discarded)
    assert sm.note_user_activity() is True
    assert sm.is_paused is False
    assert sm.pause_reason is None
    # Subsequent input is normal
    assert sm.note_user_activity() is False


@pytest.mark.asyncio
async def test_true_pause_endpoint_pauses_capture_diffing_indexing_and_segmentation(
    monkeypatch, tmp_path
):
    streamer = Streamer(
        str(tmp_path / "actions.db"),
        str(tmp_path),
        check_interval=0.005,
        segment_processors=[],
    )
    streamer._process_actions_enabled = AsyncMock()

    screen = Screen.__new__(Screen)
    screen.screens_dir = str(tmp_path)
    screen.observer_enabled = True
    screen._frame_lock = asyncio.Lock()
    screen._key_activity_lock = asyncio.Lock()
    screen._frames = {1: SimpleNamespace(width=4, height=4, rgb=bytes(48))}
    screen._frame_timestamps = {1: "100.0"}
    screen._pending_event = {"type": "click"}
    debounce_handle = Mock()
    screen._debounce_handle = debounce_handle
    screen._guard = set()
    screen._exclusion_filter = AppExclusionFilter()
    screen._activity_monitor = SimpleNamespace(
        paused=False, reason=None, note_activity=lambda: False
    )
    screen._state_machine = SensingStateMachine(keyboard_timeout=2.0)
    screen._frame_differ = FrameDiffer()
    screen._frame_differ.check_frame(1, screen._frames[1])
    screen._last_diff_results = {1: object()}
    screen._screen_history = SimpleNamespace(submit=Mock(), stop=AsyncMock())
    screen._last_active_click_time = 0.0
    screen._idle_triggered = False

    streamer._pause_predicate = screen.is_sensing_paused

    judge = SimpleNamespace(stop=AsyncMock(), start=AsyncMock())
    monkeypatch.setattr(sensing_server, "screen", screen)
    monkeypatch.setattr(sensing_server, "streamer", streamer)
    monkeypatch.setattr(sensing_server, "progress_detector", judge)

    await streamer.start()
    try:
        # Engage true pause via POST /sensing/pause
        resp = await sensing_server.configure_sensing_pause(
            sensing_server.SensingPauseRequest(paused=True, reason="sleep")
        )
        assert resp == {
            "paused": True,
            "pause_reason": "sleep",
            "observer_enabled": False,
        }
        assert screen.is_sensing_paused() is True
        assert screen._frames == {}
        assert screen._frame_timestamps == {}
        assert screen._pending_event is None
        assert screen._last_diff_results == {}
        debounce_handle.cancel.assert_called_once()
        judge.stop.assert_awaited_once()

        # Indexing (screen_history.submit) is blocked while paused
        screen._publish_history_frames([object()])
        screen._screen_history.submit.assert_not_called()

        # Streamer DB polling / segmentation is paused via pause_predicate
        streamer._process_actions_enabled.reset_mock()
        await asyncio.sleep(0.02)
        streamer._process_actions_enabled.assert_not_awaited()

        # Resume cleanly
        resp = await sensing_server.configure_sensing_pause(
            sensing_server.SensingPauseRequest(paused=False)
        )
        assert resp == {
            "paused": False,
            "pause_reason": None,
            "observer_enabled": True,
        }
        assert screen.is_sensing_paused() is False
        judge.start.assert_awaited_once()

        # Indexing and streamer resume cleanly
        fresh = [object()]
        screen._publish_history_frames(fresh)
        screen._screen_history.submit.assert_called_once_with(fresh)
        await asyncio.sleep(0.02)
        streamer._process_actions_enabled.assert_awaited()
    finally:
        await streamer.stop()


@pytest.mark.asyncio
async def test_observer_config_pause_capture_flag_engages_true_pause(
    monkeypatch, tmp_path
):
    streamer = Streamer(str(tmp_path / "actions.db"), str(tmp_path))
    screen = Screen.__new__(Screen)
    screen._frame_lock = asyncio.Lock()
    screen._frames = {1: object()}
    screen._frame_timestamps = {1: "1.0"}
    screen._pending_event = None
    screen._debounce_handle = None
    screen._guard = set()
    screen._exclusion_filter = AppExclusionFilter()
    screen._activity_monitor = SimpleNamespace(paused=False, reason=None)
    screen._state_machine = SensingStateMachine()
    screen._frame_differ = FrameDiffer()
    screen._last_diff_results = {}
    screen._screen_history = SimpleNamespace(submit=Mock())
    screen._last_active_click_time = 0.0
    screen._idle_triggered = False

    judge = SimpleNamespace(stop=AsyncMock(), start=AsyncMock())
    monkeypatch.setattr(sensing_server, "screen", screen)
    monkeypatch.setattr(sensing_server, "streamer", streamer)
    monkeypatch.setattr(sensing_server, "progress_detector", judge)

    res = await sensing_server.configure_observer(
        sensing_server.ObserverConfiguration(enabled=False, pause_capture=True)
    )
    assert res == {"enabled": False, "paused": True}
    assert screen.is_sensing_paused() is True
    screen._publish_history_frames([object()])
    screen._screen_history.submit.assert_not_called()

    res = await sensing_server.configure_observer(
        sensing_server.ObserverConfiguration(enabled=True)
    )
    assert res == {"enabled": True, "paused": False}
    assert screen.is_sensing_paused() is False
