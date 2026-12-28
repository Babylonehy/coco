"""Regression tests for non-blocking segmentation and locked cleanup in Streamer."""

from __future__ import annotations

import asyncio
import sqlite3
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image
from sensing import streamer as streamer_module
from sensing.streamer import Streamer


def _seed_db(db_path, actions: list[str]) -> None:
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE observations "
            "(id INTEGER PRIMARY KEY, content TEXT, content_type TEXT)"
        )
        conn.executemany(
            "INSERT INTO observations (id, content, content_type) VALUES (?, ?, ?)",
            [(i, act, "input_text") for i, act in enumerate(actions, start=1)],
        )


@pytest.mark.asyncio
async def test_segmentation_runs_off_event_loop_and_keeps_concurrent_tasks_responsive(
    monkeypatch, tmp_path
):
    db_path = tmp_path / "actions.db"
    screens_dir = tmp_path / "screens"
    screens_dir.mkdir()
    _seed_db(db_path, ["click_left(10.0, 20.0)", "click_left(30.0, 40.0)"])

    seg_started = threading.Event()
    allow_seg_finish = threading.Event()
    seg_thread_id: list[int] = []
    main_thread_id = threading.get_ident()

    def slow_segmentation(action_nodes, threshold=8000.0, min_steps=5):
        seg_thread_id.append(threading.get_ident())
        seg_started.set()
        allow_seg_finish.wait(timeout=3.0)
        return [action_nodes]

    monkeypatch.setattr(streamer_module, "trigger_segmentation", slow_segmentation)

    processor = SimpleNamespace(process=AsyncMock(), close=AsyncMock())
    streamer = Streamer(
        str(db_path),
        str(screens_dir),
        min_actions_threshold=2,
        segment_processors=[processor],
    )

    task = asyncio.create_task(streamer._process_actions_enabled())
    # Wait until slow_segmentation has entered its worker thread
    await asyncio.to_thread(seg_started.wait, 2.0)
    assert seg_started.is_set()
    assert seg_thread_id == [seg_thread_id[0]]
    assert seg_thread_id[0] != main_thread_id

    # Event loop MUST remain responsive (e.g. /health & SSE heartbeats)
    ticks = 0
    for _ in range(5):
        await asyncio.sleep(0.005)
        ticks += 1
    assert ticks == 5
    # Lock must NOT be held while segmentation runs in the background thread
    assert not streamer._lock.locked()
    assert await streamer.get_total_stored_actions() == 2

    allow_seg_finish.set()
    await asyncio.wait_for(task, timeout=2.0)


@pytest.mark.asyncio
async def test_screenshot_metadata_cleanup_is_locked_and_preserves_keeper_and_concurrent_appends(
    monkeypatch, tmp_path
):
    db_path = tmp_path / "actions.db"
    screens_dir = tmp_path / "screens"
    screens_dir.mkdir()

    # Create two actions with before/after screenshots
    f1_before = screens_dir / "100.0_click_left(10.0, 20.0)_before.jpg"
    f1_after = screens_dir / "101.0_click_left(10.0, 20.0)_after.jpg"
    f2_before = screens_dir / "102.0_click_left(30.0, 40.0)_before.jpg"
    f2_after = screens_dir / "103.0_click_left(30.0, 40.0)_after.jpg"
    for p in (f1_before, f1_after, f2_before, f2_after):
        Image.new("RGB", (8, 8), color=(10, 20, 30)).save(p, "JPEG")

    _seed_db(db_path, ["click_left(10.0, 20.0)", "click_left(30.0, 40.0)"])

    seg_started = threading.Event()
    allow_seg_finish = threading.Event()

    def gated_segmentation(action_nodes, threshold=8000.0, min_steps=5):
        seg_started.set()
        allow_seg_finish.wait(timeout=3.0)
        return [action_nodes]

    monkeypatch.setattr(streamer_module, "trigger_segmentation", gated_segmentation)

    streamer = Streamer(
        str(db_path),
        str(screens_dir),
        min_actions_threshold=2,
        segment_processors=[],
    )

    task = asyncio.create_task(streamer._process_actions_enabled())
    await asyncio.to_thread(seg_started.wait, 2.0)

    # Simulate a concurrent append to _stored_actions while segmentation is running
    concurrent_file = screens_dir / "200.0_concurrent_after.jpg"
    Image.new("RGB", (8, 8), color=(99, 99, 99)).save(concurrent_file, "JPEG")
    async with streamer._lock:
        streamer._stored_actions.append(
            {
                "timestamp": 200.0,
                "action": "click_left(99.0, 99.0)",
                "state_str": {"before": None, "after": str(concurrent_file)},
                "time_info": {},
            }
        )

    allow_seg_finish.set()
    await asyncio.wait_for(task, timeout=2.0)

    # Stale screenshots from the segmented snapshot were deleted; snapshot_keeper survived
    assert not f1_before.exists()
    assert not f1_after.exists()
    assert not f2_before.exists()
    assert f2_after.exists()  # snapshot_keeper
    # Concurrent entry added during segmentation was NOT wiped
    assert concurrent_file.exists()
    assert streamer._stored_actions[-1]["state_str"]["after"] == str(concurrent_file)
