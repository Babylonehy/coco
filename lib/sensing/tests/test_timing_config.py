from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sensing import sensing_server
from sensing.screen import Screen
from sensing.streamer import Streamer
from sensing.timing_config import (
    TIMING_INTERVAL_SPECS,
    TimingConfigStore,
    TimingIntervalsConfig,
    TimingIntervalsUpdate,
)


def test_default_config_matches_all_specs():
    config = TimingIntervalsConfig()
    dumped = config.model_dump()
    assert set(dumped.keys()) == {spec.key for spec in TIMING_INTERVAL_SPECS}
    for spec in TIMING_INTERVAL_SPECS:
        assert dumped[spec.key] == spec.default
        assert spec.min_value <= spec.default <= spec.max_value


@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("capture_frame_interval_ms", 99),
        ("capture_frame_interval_ms", 5001),
        ("capture_frame_interval_ms", 200.5),
        ("capture_frame_interval_ms", True),
        ("capture_frame_interval_ms", "200"),
        ("observer_interval_seconds", 0.9),
        ("observer_interval_seconds", 600.1),
        ("observer_interval_seconds", float("nan")),
        ("observer_interval_seconds", float("inf")),
        ("observer_interval_seconds", False),
        ("streamer_check_interval_seconds", 1.5),
        ("streamer_check_interval_seconds", 301.0),
        ("monitor_refresh_interval_ms", 499),
        ("monitor_refresh_interval_ms", 30001),
        ("screen_history_interval_seconds", 0.5),
        ("screen_history_interval_seconds", 301.0),
        ("event_debounce_ms", 50),
        ("event_debounce_ms", 10001),
        ("keyboard_session_timeout_ms", 200),
        ("keyboard_session_timeout_ms", 30001),
        ("scroll_debounce_ms", 99),
        ("scroll_debounce_ms", 5001),
        ("inactivity_timeout_seconds", 9.0),
        ("inactivity_timeout_seconds", 1801.0),
        ("sensing_sleep_timeout_seconds", 29.0),
        ("sensing_sleep_timeout_seconds", 3601.0),
    ],
)
def test_validation_rejects_out_of_bounds_and_invalid_types(field, bad_value):
    with pytest.raises(ValidationError):
        TimingIntervalsConfig.model_validate({field: bad_value})
    with pytest.raises(ValidationError):
        TimingIntervalsUpdate.model_validate({field: bad_value})


def test_validation_rejects_unknown_fields():
    with pytest.raises(ValidationError):
        TimingIntervalsConfig.model_validate({"nonexistent_interval": 100})
    with pytest.raises(ValidationError):
        TimingIntervalsUpdate.model_validate({"nonexistent_interval": 100})


def test_store_persists_loads_and_recovers_from_corruption(tmp_path):
    store = TimingConfigStore(tmp_path / "timing-intervals.json")
    assert store.load() == TimingIntervalsConfig()

    updated = TimingIntervalsConfig(
        capture_frame_interval_ms=350,
        observer_interval_seconds=45.0,
        streamer_check_interval_seconds=12.0,
    )
    store.save(updated)
    assert store.load() == updated

    # Corrupt file falls back cleanly to defaults without crashing
    store.path.write_text("{not valid json", encoding="utf-8")
    assert store.load() == TimingIntervalsConfig()

    # Out-of-bounds value in persisted file falls back cleanly
    store.path.write_text(
        json.dumps({"capture_frame_interval_ms": 1}), encoding="utf-8"
    )
    assert store.load() == TimingIntervalsConfig()

    # Reset writes defaults back to disk
    reset = store.reset()
    assert reset == TimingIntervalsConfig()
    assert json.loads(store.path.read_text(encoding="utf-8")) == reset.model_dump()


def test_screen_apply_timing_config_updates_all_fields_live(tmp_path):
    from sensing.event_state import SensingStateMachine

    screen = Screen.__new__(Screen)
    screen._capture_interval_ms = 200
    screen._debounce_sec = 2.0
    screen._key_activity_timeout = 2.0
    screen._state_machine = SensingStateMachine(keyboard_timeout=2.0)
    screen._scroll_debounce_sec = 0.5
    screen._idle_timeout = 60.0
    screen._activity_monitor = SimpleNamespace(idle_timeout_seconds=300.0)
    screen._monitor_refresh_sec = 2.0
    screen._screen_history_interval_seconds = None
    screen._screen_history = SimpleNamespace(interval=5.0)

    cfg = TimingIntervalsConfig(
        capture_frame_interval_ms=400,
        event_debounce_ms=1500,
        keyboard_session_timeout_ms=3500,
        scroll_debounce_ms=800,
        inactivity_timeout_seconds=90.0,
        sensing_sleep_timeout_seconds=600.0,
        monitor_refresh_interval_ms=4000,
        screen_history_interval_seconds=15.0,
    )
    screen.apply_timing_config(cfg)

    assert screen._capture_interval_ms == 400
    assert screen._debounce_sec == pytest.approx(1.5)
    assert screen._key_activity_timeout == pytest.approx(3.5)
    assert screen._state_machine.keyboard_timeout == pytest.approx(3.5)
    assert screen._scroll_debounce_sec == pytest.approx(0.8)
    assert screen._idle_timeout == pytest.approx(90.0)
    assert screen._activity_monitor.idle_timeout_seconds == pytest.approx(600.0)
    assert screen._monitor_refresh_sec == pytest.approx(4.0)
    assert screen._screen_history_interval_seconds == pytest.approx(15.0)
    assert screen._screen_history.interval == pytest.approx(15.0)


@pytest.mark.asyncio
async def test_streamer_set_check_interval_wakes_worker(tmp_path):
    streamer = Streamer(
        db_path=str(tmp_path / "actions.db"),
        screenshot_dir=str(tmp_path / "shots"),
        check_interval=60.0,
    )
    calls = 0

    async def fake_process():
        nonlocal calls
        calls += 1

    streamer._process_actions = fake_process  # type: ignore[method-assign]
    await streamer.start()
    try:
        await asyncio.sleep(0.05)
        assert calls == 1
        # Updating the interval wakes the long 60s sleep immediately.
        streamer.set_check_interval(0.05)
        await asyncio.sleep(0.12)
        assert streamer.check_interval == pytest.approx(0.05)
        assert calls >= 2
    finally:
        await streamer.stop()


def test_timing_intervals_api_get_update_reset_and_session_preservation(
    monkeypatch, tmp_path
):
    store = TimingConfigStore(tmp_path / "timing.json")
    fake_screen = MagicMock()
    fake_streamer = MagicMock()
    wake_event = asyncio.Event()

    monkeypatch.setattr(sensing_server, "_timing_config_store", store)
    monkeypatch.setattr(sensing_server, "_timing_config", TimingIntervalsConfig())
    monkeypatch.setattr(sensing_server, "screen", fake_screen)
    monkeypatch.setattr(sensing_server, "streamer", fake_streamer)
    monkeypatch.setattr(sensing_server, "_observer_ticker_wake_event", wake_event)
    monkeypatch.setattr(sensing_server, "_active_session_id", "session-123")
    monkeypatch.setattr(sensing_server, "_active_session_scenario", "student_learning")

    client = TestClient(sensing_server.app)

    # GET returns defaults + specs
    get_resp = client.get("/config/timing-intervals")
    assert get_resp.status_code == 200
    body = get_resp.json()
    assert body["intervals"] == TimingIntervalsConfig().model_dump()
    assert body["defaults"] == TimingIntervalsConfig().model_dump()
    assert len(body["specs"]) == len(TIMING_INTERVAL_SPECS)

    # PUT partial update persists, applies live, and preserves active session
    put_resp = client.put(
        "/config/timing-intervals",
        json={
            "capture_frame_interval_ms": 500,
            "observer_interval_seconds": 1,
            "streamer_check_interval_seconds": 10,
            "inactivity_timeout_seconds": 120,
        },
    )
    assert put_resp.status_code == 200
    updated = put_resp.json()["intervals"]
    assert updated["capture_frame_interval_ms"] == 500
    assert updated["observer_interval_seconds"] == 1.0
    assert updated["streamer_check_interval_seconds"] == 10.0
    assert updated["inactivity_timeout_seconds"] == 120.0
    # Unspecified fields remain at their current values
    assert updated["event_debounce_ms"] == 2000

    fake_screen.apply_timing_config.assert_called_once()
    fake_streamer.set_check_interval.assert_called_once_with(10.0)
    assert wake_event.is_set()
    assert store.load().capture_frame_interval_ms == 500
    assert store.load().observer_interval_seconds == 1.0
    # Active session state was NOT disrupted
    assert sensing_server._active_session_id == "session-123"
    assert sensing_server._active_session_scenario == "student_learning"

    # Invalid values return 422 without overwriting persisted config
    bad_resp = client.put(
        "/config/timing-intervals",
        json={"capture_frame_interval_ms": 10},
    )
    assert bad_resp.status_code == 422
    assert store.load().capture_frame_interval_ms == 500

    # POST alias also works
    post_resp = client.post(
        "/config/timing-intervals",
        json={"scroll_debounce_ms": 750},
    )
    assert post_resp.status_code == 200
    assert post_resp.json()["intervals"]["scroll_debounce_ms"] == 750
    assert post_resp.json()["intervals"]["capture_frame_interval_ms"] == 500

    # Reset restores defaults and applies live
    reset_resp = client.post("/config/timing-intervals/reset")
    assert reset_resp.status_code == 200
    assert reset_resp.json()["intervals"] == TimingIntervalsConfig().model_dump()
    assert store.load() == TimingIntervalsConfig()
    assert sensing_server._active_session_id == "session-123"
