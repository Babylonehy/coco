"""Tests for configurable app/window exclusion filtering and HTTP endpoints."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sensing import sensing_server
from sensing.event_state import SensingStateMachine
from sensing.exclusions import AppExclusionFilter, WindowInfo
from sensing.screen import Screen


def test_exclusion_filter_matches_app_bundle_and_window_title():
    filt = AppExclusionFilter(
        excluded_apps=["1Password", "Keychain*"],
        excluded_bundle_ids=["com.apple.keychainaccess", "com.agilebits.*"],
        excluded_window_titles=["Incognito", "Private Browsing", "*Bank*"],
    )

    assert filt.is_excluded(WindowInfo(app_name="1password")) is True
    assert filt.is_excluded(WindowInfo(app_name="Keychain Access")) is True
    assert (
        filt.is_excluded(
            WindowInfo(app_name="Other", bundle_id="COM.AGILEBITS.ONEPASSWORD7")
        )
        is True
    )
    assert (
        filt.is_excluded(
            WindowInfo(app_name="Google Chrome", window_title="Docs - Incognito")
        )
        is True
    )
    assert (
        filt.is_excluded(
            WindowInfo(app_name="Safari", window_title="My Bank Statement")
        )
        is True
    )

    # Non-matching app/window passes through
    assert (
        filt.is_excluded(
            WindowInfo(
                app_name="Visual Studio Code",
                bundle_id="com.microsoft.VSCode",
                window_title="screen.py - coco",
            )
        )
        is False
    )
    assert filt.is_excluded(None) is False


def test_exclusion_filter_from_env_and_live_update(monkeypatch):
    monkeypatch.setenv("COCO_EXCLUDED_APPS", "1Password, Signal")
    monkeypatch.setenv("COCO_EXCLUDED_BUNDLE_IDS", "org.whispersystems.signal-desktop")
    monkeypatch.setenv("COCO_EXCLUDED_WINDOW_TITLES", "Private, Secret")

    filt = AppExclusionFilter.from_env()
    assert filt.to_dict() == {
        "excluded_apps": ["1Password", "Signal"],
        "excluded_bundle_ids": ["org.whispersystems.signal-desktop"],
        "excluded_window_titles": ["Private", "Secret"],
    }

    filt.update(excluded_apps=["Bitwarden"])
    assert filt.to_dict()["excluded_apps"] == ["Bitwarden"]
    # Omitted fields remain unchanged
    assert filt.to_dict()["excluded_window_titles"] == ["Private", "Secret"]


@pytest.mark.asyncio
async def test_screen_skips_indexing_and_key_events_for_excluded_window(tmp_path):
    active_window = [
        WindowInfo(
            app_name="1Password",
            bundle_id="com.1password.1password",
            window_title="Vault",
        )
    ]

    screen = Screen.__new__(Screen)
    screen.screens_dir = str(tmp_path)
    screen.observer_enabled = True
    screen.update_queue = asyncio.Queue()
    screen._frame_lock = asyncio.Lock()
    screen._key_activity_lock = asyncio.Lock()
    screen._frames = {1: SimpleNamespace(width=8, height=8, rgb=bytes(8 * 8 * 3))}
    screen._frame_timestamps = {1: "100.0"}
    screen._mons = [{"left": 0, "top": 0, "width": 1000, "height": 800}]
    screen._guard = set()
    screen._exclusion_filter = AppExclusionFilter(
        excluded_apps=["1Password"],
        excluded_window_titles=["Incognito"],
    )
    screen._active_window_provider = lambda: active_window[0]
    screen._activity_monitor = SimpleNamespace(
        paused=False, reason=None, note_activity=lambda: False
    )
    screen._state_machine = SensingStateMachine()
    screen._screen_history = SimpleNamespace(submit=Mock())
    screen._last_active_click_time = 0.0
    screen._idle_triggered = False

    async def run_inline(func, *args, **kwargs):
        return func(*args, **kwargs)

    screen._run_in_thread = run_inline

    # While 1Password is active: _skip() is True, indexing and key events are skipped
    assert screen._skip() is True
    screen._publish_history_frames([object()])
    screen._screen_history.submit.assert_not_called()
    await screen._handle_key_event("'s'", "press", cursor_pos=(50, 50), now=100.0)
    assert screen.update_queue.empty()

    # Switch to a non-excluded window: indexing and key events work normally
    active_window[0] = WindowInfo(
        app_name="VSCode", bundle_id="com.microsoft.VSCode", window_title="main.py"
    )
    assert screen._skip() is False
    frames = [object()]
    screen._publish_history_frames(frames)
    screen._screen_history.submit.assert_called_once_with(frames)
    await screen._handle_key_event("'a'", "press", cursor_pos=(50, 50), now=101.0)
    assert not screen.update_queue.empty()


def test_sensing_exclusions_http_endpoints(monkeypatch):
    screen = Screen.__new__(Screen)
    screen._exclusion_filter = AppExclusionFilter(excluded_apps=["1Password"])
    monkeypatch.setattr(sensing_server, "screen", screen)

    client = TestClient(sensing_server.app)
    resp = client.get("/sensing/exclusions")
    assert resp.status_code == 200
    assert resp.json() == {
        "excluded_apps": ["1Password"],
        "excluded_bundle_ids": [],
        "excluded_window_titles": [],
    }

    resp = client.post(
        "/sensing/exclusions",
        json={
            "excluded_apps": ["1Password", "Keychain Access"],
            "excluded_bundle_ids": ["com.1password.1password"],
            "excluded_window_titles": ["Incognito"],
        },
    )
    assert resp.status_code == 200
    assert resp.json() == {
        "excluded_apps": ["1Password", "Keychain Access"],
        "excluded_bundle_ids": ["com.1password.1password"],
        "excluded_window_titles": ["Incognito"],
    }
