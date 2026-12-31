"""Modified from https://github.com/GeneralUserModels/gum/blob/main/gum/observers/screen.py"""

from __future__ import annotations

import asyncio
import gc
import logging
import os
import re
import sys
import time
from collections import deque
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Literal

import mss
from PIL import Image
from pydantic import BaseModel, Field
from screen_history.bridge import HistoryFrame, ScreenHistory
from sensing.activity import SensingActivityMonitor
from sensing.capture_client import CaptureClient
from sensing.event_state import PendingKeyFrame, SensingStateMachine
from sensing.exclusions import (
    AppExclusionFilter,
    WindowInfo,
    get_active_window_info,
)
from sensing.native_accel import (
    FrameDiffer,
    FrameDiffResult,
    RegionMask,
    extract_frame_bytes,
    save_jpeg,
)
from sensing.observer import Observer
from sensing.timing_config import TimingIntervalsConfig

try:
    from pynput import keyboard, mouse  # still synchronous
except ImportError:

    class _UnavailableInputModule:
        class Controller:
            @property
            def position(self) -> tuple[float, float]:
                raise RuntimeError("pynput is not installed on this platform")

        class Listener:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                pass

            def start(self) -> None:
                pass

            def stop(self) -> None:
                pass

        class GlobalHotKeys(Listener):
            pass

    keyboard = _UnavailableInputModule()  # type: ignore[assignment]
    mouse = _UnavailableInputModule()  # type: ignore[assignment]

_IS_MACOS = sys.platform == "darwin"

if _IS_MACOS:
    import Quartz
    from shapely.geometry import box
    from shapely.ops import unary_union


class Update(BaseModel):
    content: str = Field(..., description="The content of the update")
    content_type: Literal["input_text", "input_image"] = Field(
        ..., description="The type of the update"
    )


@dataclass(frozen=True)
class MonitorSnapshot:
    """A saved frame plus the display topology that gives it meaning."""

    image_path: str
    timestamp: str
    monitor_id: str
    monitor_index: int
    left: int
    top: int
    width: int
    height: int
    is_primary: bool
    cursor_here: bool
    last_interaction_here: bool
    topology_generation: int
    capture_group_id: str


###############################################################################
# Window‑geometry helpers (macOS only via Quartz; no-op on other platforms)   #
###############################################################################


if _IS_MACOS:

    def _save_native_display_at_point(x: float, y: float, path: str) -> bool:
        """Save the macOS display under ``(x, y)`` as a native-pixel PNG.

        ``mss`` follows the logical display size on Retina screens (for example
        1728×1117 for a 3456×2234 panel). ``CGDisplayCreateImage`` returns the
        display's backing pixels, so a hot-key capture remains sharp when shown
        edge-to-edge in the annotation overlay.
        """
        try:
            err, display_ids, count = Quartz.CGGetActiveDisplayList(  # type: ignore
                16, None, None
            )
            if err != Quartz.kCGErrorSuccess:  # type: ignore
                return False

            display_id = None
            for candidate in display_ids[:count]:
                bounds = Quartz.CGDisplayBounds(candidate)  # type: ignore
                if (
                    bounds.origin.x <= x < bounds.origin.x + bounds.size.width
                    and bounds.origin.y <= y < bounds.origin.y + bounds.size.height
                ):
                    display_id = candidate
                    break
            if display_id is None:
                return False

            cg_image = Quartz.CGDisplayCreateImage(display_id)  # type: ignore
            if cg_image is None:
                return False
            encoded_path = os.fsencode(path)
            file_url = Quartz.CFURLCreateFromFileSystemRepresentation(  # type: ignore
                None, encoded_path, len(encoded_path), False
            )
            destination = Quartz.CGImageDestinationCreateWithURL(  # type: ignore
                file_url, "public.png", 1, None
            )
            if destination is None:
                return False
            Quartz.CGImageDestinationAddImage(destination, cg_image, None)  # type: ignore
            return bool(Quartz.CGImageDestinationFinalize(destination))  # type: ignore
        except Exception as exc:  # native capture is best-effort; mss is fallback
            logging.getLogger("Screen").warning(
                "Native-resolution hot-key capture failed: %s", exc
            )
            return False

    def _get_global_bounds() -> tuple[float, float, float, float]:
        """Return a bounding box enclosing **all** physical displays.

        Returns
        -------
        (min_x, min_y, max_x, max_y) tuple in Quartz global coordinates.
        """
        err, ids, cnt = Quartz.CGGetActiveDisplayList(16, None, None)  # type: ignore
        if err != Quartz.kCGErrorSuccess:  # type: ignore
            raise OSError(f"CGGetActiveDisplayList failed: {err}")

        min_x = min_y = float("inf")
        max_x = max_y = -float("inf")
        for did in ids[:cnt]:
            r = Quartz.CGDisplayBounds(did)  # type: ignore
            x0, y0 = r.origin.x, r.origin.y
            x1, y1 = x0 + r.size.width, y0 + r.size.height
            min_x, min_y = min(min_x, x0), min(min_y, y0)
            max_x, max_y = max(max_x, x1), max(max_y, y1)
        return min_x, min_y, max_x, max_y

    def _get_visible_windows() -> list[tuple[dict, float]]:
        """List *onscreen* windows with their visible‑area ratio.

        Each tuple is ``(window_info_dict, visible_ratio)`` where *visible_ratio*
        is in ``[0.0, 1.0]``.  Internal system windows (Dock, WindowServer, …) are
        ignored.
        """
        _, _, _, gmax_y = _get_global_bounds()

        opts = (
            Quartz.kCGWindowListOptionOnScreenOnly  # type: ignore
            | Quartz.kCGWindowListOptionIncludingWindow  # type: ignore
        )
        wins = Quartz.CGWindowListCopyWindowInfo(opts, Quartz.kCGNullWindowID)  # type: ignore

        occupied = None  # running union of opaque regions above the current window
        result: list[tuple[dict, float]] = []

        for info in wins:
            owner = info.get("kCGWindowOwnerName", "")
            if owner in ("Dock", "WindowServer", "Window Server"):
                continue

            bounds = info.get("kCGWindowBounds", {})
            x, y, w, h = (
                bounds.get("X", 0),
                bounds.get("Y", 0),
                bounds.get("Width", 0),
                bounds.get("Height", 0),
            )
            if w <= 0 or h <= 0:
                continue  # hidden or minimised

            inv_y = gmax_y - y - h  # Quartz→Shapely Y‑flip
            poly = box(x, inv_y, x + w, inv_y + h)
            if poly.is_empty:
                continue

            visible = poly if occupied is None else poly.difference(occupied)
            if not visible.is_empty:
                ratio = visible.area / poly.area
                result.append((info, ratio))
                occupied = poly if occupied is None else unary_union([occupied, poly])

        return result

    def _is_app_visible(names: Iterable[str]) -> bool:
        """Return *True* if **any** window from *names* is at least partially visible."""
        targets = set(names)
        return any(
            info.get("kCGWindowOwnerName", "") in targets and ratio > 0
            for info, ratio in _get_visible_windows()
        )

else:

    def _save_native_display_at_point(x: float, y: float, path: str) -> bool:
        """Native display capture is only available on macOS."""
        return False

    def _is_app_visible(names: Iterable[str]) -> bool:  # type: ignore[misc]
        """Non-macOS stub: window visibility detection not available."""
        return False


###############################################################################
# Screen observer                                                             #
###############################################################################


class Screen(Observer):
    """
    Capture before/after screenshots around user interactions.
    Blocking work (Quartz, mss, Pillow, OpenAI Vision) is executed in
    background threads via `asyncio.to_thread`.

    Keyboard events are optimized to save disk space:
    - Only the first and last screenshots are kept for consecutive key presses
    - Intermediate screenshots are automatically deleted
    - A keyboard session ends after `keyboard_timeout` seconds of inactivity
    """

    _CAPTURE_FPS: int = 5  # Reduced from 10 to 5 to reduce memory pressure
    _PERIODIC_SEC: int = 30
    _DEBOUNCE_SEC: float = 2.0
    _MON_START: int = 1  # first real display in mss
    _MONITOR_REFRESH_SEC: float = 2.0
    _MEMORY_CLEANUP_INTERVAL: int = 30  # Force GC every 30 frames instead of 50
    _MAX_WORKERS: int = 4  # Limit thread pool size to prevent exhaustion

    # Scroll filtering constants
    _SCROLL_DEBOUNCE_SEC: float = 0.8  # Minimum time between scroll events
    _SCROLL_MIN_DISTANCE: float = 8.0  # Minimum scroll distance to log
    _SCROLL_MAX_FREQUENCY: int = 8  # Max scroll events per second
    _SCROLL_SESSION_TIMEOUT: float = 3.0  # Timeout for scroll sessions

    # ─────────────────────────────── construction
    def __init__(
        self,
        screenshots_dir: str = "~/Downloads/coco-records/screenshots",
        hotkey_captures_dir: str | None = None,
        skip_when_visible: str | list[str] | None = None,
        history_k: int = 10,
        debug: bool = False,
        keyboard_timeout: float = 2.0,
        gdrive_dir: str = "screenshots",
        client_secrets_path: str = "~/Desktop/client_secrets.json",
        scroll_debounce_sec: float = 0.5,
        scroll_min_distance: float = 5.0,
        scroll_max_frequency: int = 10,
        scroll_session_timeout: float = 2.0,
        enable_global_hotkey: bool = False,
        sensing_idle_timeout: float = 300.0,
        excluded_apps: Iterable[str] | None = None,
        excluded_bundle_ids: Iterable[str] | None = None,
        excluded_window_titles: Iterable[str] | None = None,
        active_window_provider: Callable[[], WindowInfo | None] | None = None,
        diff_masks: Iterable[RegionMask | tuple[float, float, float, float]]
        | None = None,
        diff_cell_threshold: int = 12,
        min_change_ratio: float = 0.0,
    ) -> None:
        self.screens_dir = os.path.abspath(os.path.expanduser(screenshots_dir))
        os.makedirs(self.screens_dir, exist_ok=True)

        # Hot-key capture directory: sibling of screenshots_dir by default.
        if hotkey_captures_dir is not None:
            self._hotkey_dir = os.path.abspath(os.path.expanduser(hotkey_captures_dir))
        else:
            self._hotkey_dir = os.path.join(
                os.path.dirname(self.screens_dir), "hotkey_captures"
            )
        os.makedirs(self._hotkey_dir, exist_ok=True)

        self._guard = (
            {skip_when_visible}
            if isinstance(skip_when_visible, str)
            else set(skip_when_visible or [])
        )

        self.debug = debug

        # Custom thread pool to prevent exhaustion
        self._thread_pool = ThreadPoolExecutor(max_workers=self._MAX_WORKERS)

        # Runtime-configurable timing intervals
        self._capture_interval_ms: int = round(1000 / self._CAPTURE_FPS)
        self._debounce_sec: float = self._DEBOUNCE_SEC
        self._monitor_refresh_sec: float = self._MONITOR_REFRESH_SEC
        self._screen_history_interval_seconds: float | None = None

        # Scroll filtering configuration
        self._scroll_debounce_sec = scroll_debounce_sec
        self._scroll_min_distance = scroll_min_distance
        self._scroll_max_frequency = scroll_max_frequency
        self._scroll_session_timeout = scroll_session_timeout

        # state shared with worker
        self._frames: dict[int, Any] = {}
        self._frame_timestamps: dict[int, str] = {}
        self._frame_lock = asyncio.Lock()

        self._history: deque[str] = deque(maxlen=max(0, history_k))
        self._pending_event: dict | None = None
        self._debounce_handle: asyncio.TimerHandle | None = None

        # keyboard activity & pause state machine (decoupled from JPEG I/O)
        self._key_activity_timeout: float = (
            keyboard_timeout  # seconds of inactivity to consider session ended
        )
        self._key_activity_lock = asyncio.Lock()
        self._state_machine = SensingStateMachine(keyboard_timeout=keyboard_timeout)

        # App/window exclusion filter (merges legacy skip_when_visible with
        # configurable app names, bundle IDs, and window titles)
        self._exclusion_filter = AppExclusionFilter.from_env(
            excluded_apps=list(excluded_apps or []) + list(self._guard),
            excluded_bundle_ids=excluded_bundle_ids,
            excluded_window_titles=excluded_window_titles,
        )
        self._active_window_provider: Callable[[], WindowInfo | None] = (
            active_window_provider or get_active_window_info
        )

        # Fast 64x36 grayscale grid frame differ with optional region masking
        self._frame_differ = FrameDiffer(
            masks=diff_masks,
            cell_threshold=diff_cell_threshold,
            min_change_ratio=min_change_ratio,
        )
        self._last_diff_results: dict[int, FrameDiffResult] = {}
        self.visual_revision = 0

        # scroll activity tracking
        self._scroll_last_time: float | None = None
        self._scroll_last_position: tuple[float, float] | None = None
        self._scroll_session_start: float | None = None
        self._scroll_event_count: int = 0
        self._scroll_lock = asyncio.Lock()

        # last_active_click_time
        self._last_active_click_time: float = time.time()
        self._last_active_click_monitor_idx: int | None = None
        self._idle_triggered: bool = False
        self._idle_timeout: float = 60.0
        self._on_idle_callback = None
        self._on_user_prompt_callback = None
        self._on_hotkey_callback = None
        self._enable_global_hotkey = enable_global_hotkey
        self._activity_monitor = SensingActivityMonitor(sensing_idle_timeout)

        # Monitor list populated once the _worker starts mss — used by
        # capture_for_hotkey() to determine which monitor is under the cursor.
        self._mons: list[dict] = []
        self._topology_generation: int = 0
        self.observer_enabled = True
        self._screen_history = ScreenHistory.from_env()
        self._screen_history_lock = asyncio.Lock()
        self._capture_client: CaptureClient | None = None

        # call parent
        super().__init__()

        # Adjust settings for high-DPI displays
        if self._detect_high_dpi():
            self._CAPTURE_FPS = 3  # Even lower FPS for high-DPI displays
            self._capture_interval_ms = round(1000 / self._CAPTURE_FPS)
            self._MEMORY_CLEANUP_INTERVAL = 20  # More frequent cleanup
            if self.debug:
                logging.getLogger("Screen").info(
                    "High-DPI display detected, using conservative settings"
                )

    def apply_timing_config(self, config: TimingIntervalsConfig) -> None:
        """Apply validated timing intervals live without disrupting capture."""
        self._capture_interval_ms = config.capture_frame_interval_ms
        self._debounce_sec = config.event_debounce_ms / 1000.0
        self._key_activity_timeout = config.keyboard_session_timeout_ms / 1000.0
        state_machine = getattr(self, "_state_machine", None)
        if state_machine is not None:
            state_machine.set_keyboard_timeout(self._key_activity_timeout)
        self._scroll_debounce_sec = config.scroll_debounce_ms / 1000.0
        self._idle_timeout = config.inactivity_timeout_seconds
        self._activity_monitor.idle_timeout_seconds = (
            config.sensing_sleep_timeout_seconds
        )
        self._monitor_refresh_sec = config.monitor_refresh_interval_ms / 1000.0
        self._screen_history_interval_seconds = config.screen_history_interval_seconds
        if self._screen_history is not None:
            self._screen_history.interval = config.screen_history_interval_seconds

    def set_idle_timeout(self, timeout_seconds: float) -> None:
        """Update the idle timeout at runtime (e.g. from a session config request)."""
        self._idle_timeout = timeout_seconds
        # Reset idle state so the new timeout takes effect from now
        self._idle_triggered = False

    def reset_idle_timer(self) -> None:
        """Reset the idle timer as if the user just interacted.

        Called when guidance is delivered so the pause detector doesn't
        immediately re-fire before the student has time to absorb the hint.
        """
        self._last_active_click_time = time.time()
        self._idle_triggered = False

    def is_sensing_paused(self) -> bool:
        """Return whether capture is paused (manual Sleep or idle/display sleep)."""
        state_machine = getattr(self, "_state_machine", None)
        if state_machine is not None and state_machine.is_paused:
            return True
        monitor = getattr(self, "_activity_monitor", None)
        return bool(getattr(monitor, "paused", False))

    @property
    def pause_reason(self) -> str | None:
        """Return the active pause reason, or None if sensing is active."""
        state_machine = getattr(self, "_state_machine", None)
        if state_machine is not None and state_machine.is_paused:
            return state_machine.pause_reason
        monitor = getattr(self, "_activity_monitor", None)
        if monitor is not None and getattr(monitor, "paused", False):
            return getattr(monitor, "reason", None)
        return None

    async def set_paused(self, paused: bool, reason: str = "sleep") -> None:
        """Engage or release true pause (halts capture, diffing, and indexing).

        On pause, any active keyboard burst is flushed cleanly and stale frame
        buffers / diff baselines are cleared so resuming never pairs old frames
        with new input.
        """
        state_machine = getattr(self, "_state_machine", None)
        if paused:
            pending = (
                state_machine.pause(reason=reason)
                if state_machine is not None
                else None
            )
            if pending is not None:
                await self._save_pending_key_frame(pending, "final")
            self._pending_event = None
            debounce_handle = getattr(self, "_debounce_handle", None)
            if debounce_handle is not None:
                debounce_handle.cancel()
                self._debounce_handle = None
            frame_lock = getattr(self, "_frame_lock", None)
            if frame_lock is not None:
                async with frame_lock:
                    getattr(self, "_frames", {}).clear()
                    getattr(self, "_frame_timestamps", {}).clear()
            else:
                getattr(self, "_frames", {}).clear()
                getattr(self, "_frame_timestamps", {}).clear()
            differ = getattr(self, "_frame_differ", None)
            if differ is not None:
                differ.reset()
            getattr(self, "_last_diff_results", {}).clear()
        else:
            if state_machine is not None:
                state_machine.resume()
            self._pending_event = None
            debounce_handle = getattr(self, "_debounce_handle", None)
            if debounce_handle is not None:
                debounce_handle.cancel()
                self._debounce_handle = None
            frame_lock = getattr(self, "_frame_lock", None)
            if frame_lock is not None:
                async with frame_lock:
                    getattr(self, "_frames", {}).clear()
                    getattr(self, "_frame_timestamps", {}).clear()
            else:
                getattr(self, "_frames", {}).clear()
                getattr(self, "_frame_timestamps", {}).clear()
            differ = getattr(self, "_frame_differ", None)
            if differ is not None:
                differ.reset()
            getattr(self, "_last_diff_results", {}).clear()
            self.reset_idle_timer()

    async def pause(self, reason: str = "sleep") -> None:
        """Enter true pause mode (alias for ``set_paused(True, reason=reason)``)."""
        await self.set_paused(True, reason=reason)

    async def resume(self) -> None:
        """Resume sensing cleanly after pause (alias for ``set_paused(False)``)."""
        await self.set_paused(False)

    def set_exclusions(
        self,
        *,
        excluded_apps: Iterable[str] | None = None,
        excluded_bundle_ids: Iterable[str] | None = None,
        excluded_window_titles: Iterable[str] | None = None,
    ) -> dict[str, list[str]]:
        """Update app/window exclusion lists at runtime."""
        filt = getattr(self, "_exclusion_filter", None)
        if filt is None:
            filt = AppExclusionFilter()
            self._exclusion_filter = filt
        filt.update(
            excluded_apps=excluded_apps,
            excluded_bundle_ids=excluded_bundle_ids,
            excluded_window_titles=excluded_window_titles,
        )
        return filt.to_dict()

    def get_exclusions(self) -> dict[str, list[str]]:
        """Return currently configured app/window exclusion rules."""
        filt = getattr(self, "_exclusion_filter", None)
        if filt is None:
            return {
                "excluded_apps": [],
                "excluded_bundle_ids": [],
                "excluded_window_titles": [],
            }
        return filt.to_dict()

    def set_diff_masks(
        self,
        masks: Iterable[RegionMask | tuple[float, float, float, float]] | None,
    ) -> None:
        """Configure normalized exclusion masks for 64x36 frame diffing."""
        differ = getattr(self, "_frame_differ", None)
        if differ is not None:
            differ.set_masks(list(masks) if masks is not None else [])

    def get_last_diff(self, monitor_index: int) -> FrameDiffResult | None:
        """Return the most recent 64x36 diff result for ``monitor_index``."""
        return getattr(self, "_last_diff_results", {}).get(monitor_index)

    def _note_user_activity(self) -> bool:
        """Record input, returning True if this input woke dormant sensing or sensing is manually paused."""
        state_machine = getattr(self, "_state_machine", None)
        if state_machine is not None and state_machine.is_manually_paused:
            return True
        self._last_active_click_time = time.time()
        self._idle_triggered = False
        woke_activity = self._activity_monitor.note_activity()
        woke_sm = (
            state_machine.note_user_activity() if state_machine is not None else False
        )
        return woke_activity or woke_sm

    def register_on_idle(self, callback):
        """Register a callback to be called when idle is detected."""
        self._on_idle_callback = callback

    def register_on_user_prompt(self, callback):
        """Register a callback to be called when a user prompt is received."""
        self._on_user_prompt_callback = callback

    def register_on_hotkey(self, callback) -> None:
        """Register an async callback invoked after each hot-key capture.

        The callback receives ``(image_path: str, timestamp: str)`` keyword args.
        """
        self._on_hotkey_callback = callback

    async def _handle_user_prompt(self, user_text: str) -> None:
        """Handle a user prompt event."""
        image_path, timestamp = await self._inspect()
        if self._on_user_prompt_callback:
            asyncio.create_task(
                self._on_user_prompt_callback(
                    user_text=user_text,
                    image_path=image_path,
                    timestamp=timestamp,
                )
            )

    @staticmethod
    def _mon_for(x: float, y: float, mons: list[dict]) -> int | None:
        for idx, m in enumerate(mons, 1):
            if (
                m["left"] <= x < m["left"] + m["width"]
                and m["top"] <= y < m["top"] + m["height"]
            ):
                return idx
        return None

    @staticmethod
    def _monitor_topology(monitors: list[dict]) -> tuple[tuple[Any, ...], ...]:
        """Return the capture-relevant identity and geometry of each display."""
        return tuple(
            (
                monitor.get("left"),
                monitor.get("top"),
                monitor.get("width"),
                monitor.get("height"),
                monitor.get("display_id"),
                monitor.get("unique_id"),
                monitor.get("output"),
                monitor.get("is_primary"),
            )
            for monitor in monitors
        )

    @staticmethod
    def _enumerate_monitors() -> list[dict]:
        """Read a fresh display list, bypassing MSS's per-instance cache."""
        with mss.mss() as probe:
            monitors = [dict(monitor) for monitor in probe.monitors[1:]]

        # MSS exposes geometry but no durable identity on macOS. Match the
        # geometry to CoreGraphics so a display keeps its ID after displays are
        # rearranged and positional MSS indices change.
        if _IS_MACOS:
            try:
                err, display_ids, count = Quartz.CGGetActiveDisplayList(  # type: ignore
                    16, None, None
                )
                if err == Quartz.kCGErrorSuccess:  # type: ignore
                    native_displays: dict[
                        tuple[int, int, int, int], tuple[int, bool]
                    ] = {}
                    for display_id in display_ids[:count]:
                        bounds = Quartz.CGDisplayBounds(display_id)  # type: ignore
                        geometry = (
                            round(bounds.origin.x),
                            round(bounds.origin.y),
                            round(bounds.size.width),
                            round(bounds.size.height),
                        )
                        native_displays[geometry] = (
                            int(display_id),
                            bool(Quartz.CGDisplayIsMain(display_id)),  # type: ignore
                        )
                    for monitor in monitors:
                        geometry = (
                            int(monitor["left"]),
                            int(monitor["top"]),
                            int(monitor["width"]),
                            int(monitor["height"]),
                        )
                        native = native_displays.get(geometry)
                        if native is not None:
                            monitor["display_id"], monitor["is_primary"] = native
            except Exception as exc:
                logging.getLogger("Screen").debug(
                    "Could not attach CoreGraphics display IDs: %s", exc
                )

        for index, monitor in enumerate(monitors, start=1):
            monitor.setdefault("is_primary", index == 1)
        return monitors

    @staticmethod
    def _monitor_id(monitor: dict, monitor_index: int) -> str:
        """Return a prompt- and filename-safe identity for a display."""
        for key in ("display_id", "unique_id", "output"):
            value = monitor.get(key)
            if value not in (None, ""):
                token = re.sub(r"[^A-Za-z0-9.-]+", "-", str(value)).strip("-")
                if token:
                    return f"{key}-{token}"
        # Geometry is a deterministic fallback on platforms where the capture
        # backend does not expose a hardware display ID.
        geometry = "-".join(
            str(int(monitor.get(key, 0))).replace("-", "m")
            for key in ("left", "top", "width", "height")
        )
        return f"geometry-{geometry}-index-{monitor_index}"

    async def _refresh_monitor_topology(
        self, monitors: list[dict]
    ) -> tuple[list[dict], bool]:
        """Refresh displays and discard state tied to obsolete monitor indices."""
        refreshed = await self._run_in_thread(self._enumerate_monitors)
        if self._monitor_topology(refreshed) == self._monitor_topology(monitors):
            return monitors, False

        log = logging.getLogger("Screen")
        log.info(
            "Display topology changed: %s -> %s",
            self._monitor_topology(monitors),
            self._monitor_topology(refreshed),
        )

        # Monitor indices are positional. Once displays are added, removed, or
        # rearranged, cached frames and pending events can point at the wrong
        # physical display, so reset them before publishing the new topology.
        if self._debounce_handle:
            self._debounce_handle.cancel()
            self._debounce_handle = None
        self._pending_event = None
        self._last_active_click_monitor_idx = None
        async with self._frame_lock:
            self._frames.clear()
            getattr(self, "_frame_timestamps", {}).clear()
        differ = getattr(self, "_frame_differ", None)
        if differ is not None:
            differ.reset()
        getattr(self, "_last_diff_results", {}).clear()

        self._mons = refreshed
        self._topology_generation = getattr(self, "_topology_generation", 0) + 1
        return refreshed, True

    async def _run_in_thread(self, func, *args, **kwargs):
        """Run a function in the custom thread pool."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            self._thread_pool, lambda: func(*args, **kwargs)
        )

    @asynccontextmanager
    async def _capture_backend(self):
        if _IS_MACOS:
            async with CaptureClient() as capture:
                self._capture_client = capture
                yield capture.grab
        else:
            # Preserve the existing in-process MSS/thread-pool path on Windows
            # and Linux until process isolation is validated on those platforms.
            with mss.mss() as capture:

                async def grab(monitor):
                    return await self._run_in_thread(capture.grab, monitor)

                yield grab

    def _detect_high_dpi(self) -> bool:
        """Detect if running on a high-DPI display and adjust settings."""
        try:
            # Check if any monitor has high resolution (likely Retina)
            with mss.mss() as sct:
                for monitor in sct.monitors[1:]:  # Skip monitor 0 (all monitors)
                    if monitor["width"] > 2560 or monitor["height"] > 1600:
                        return True
        except Exception:
            pass
        return False

    def _should_log_scroll(self, x: float, y: float, dx: float, dy: float) -> bool:
        """
        Determine if a scroll event should be logged based on filtering criteria.

        Returns True if the scroll event should be logged, False otherwise.
        """
        current_time = time.time()

        # Check if this is a new scroll session
        if (
            self._scroll_session_start is None
            or current_time - self._scroll_session_start > self._scroll_session_timeout
        ):
            # Start new session
            self._scroll_session_start = current_time
            self._scroll_event_count = 0
            self._scroll_last_position = (x, y)
            self._scroll_last_time = current_time
            return True

        # Check debounce time
        if (
            self._scroll_last_time is not None
            and current_time - self._scroll_last_time < self._scroll_debounce_sec
        ):
            return False

        # Check minimum distance
        if self._scroll_last_position is not None:
            distance = (
                (x - self._scroll_last_position[0]) ** 2
                + (y - self._scroll_last_position[1]) ** 2
            ) ** 0.5
            if distance < self._scroll_min_distance:
                return False

        # Check frequency limit
        self._scroll_event_count += 1
        session_duration = current_time - self._scroll_session_start
        if session_duration > 0:
            frequency = self._scroll_event_count / session_duration
            if frequency > self._scroll_max_frequency:
                return False

        # Update tracking state
        self._scroll_last_position = (x, y)
        self._scroll_last_time = current_time

        return True

    # ─────────────────────────────── I/O helpers
    @staticmethod
    def _encode_and_write_frame(
        frame: Any,
        path: str,
        lossless: bool,
    ) -> None:
        """Encode and write a raw frame to disk (runs off the asyncio event loop)."""
        if lossless:
            image = Image.frombytes("RGB", (frame.width, frame.height), frame.rgb)
            try:
                image.save(path, "PNG", optimize=True)
            finally:
                del image
            return

        data, width, height, pixel_format = extract_frame_bytes(frame)
        save_jpeg(
            path,
            data,
            width,
            height,
            pixel_format=pixel_format,
            quality=70,
        )

    async def _save_frame(
        self,
        frame,
        tag: str,
        target_dir: str | None = None,
        lossless: bool = False,
        *,
        timestamp: str | None = None,
        monitor: dict | None = None,
        monitor_index: int | None = None,
    ) -> tuple[str, str]:
        ts = timestamp or f"{time.time():.5f}"
        save_dir = target_dir if target_dir is not None else self.screens_dir
        extension = "png" if lossless else "jpg"
        monitor_tag = ""
        if monitor is not None and monitor_index is not None:
            monitor_tag = (
                f"monitor-{self._monitor_id(monitor, monitor_index)}_"
                f"index-{monitor_index}_"
            )
        path = os.path.join(save_dir, f"{ts}_{monitor_tag}{tag}.{extension}")
        await self._run_in_thread(self._encode_and_write_frame, frame, path, lossless)
        return path, ts

    async def _save_pending_key_frame(
        self, pending: PendingKeyFrame, suffix: str
    ) -> str:
        """Encode and write a single keyboard session boundary frame (first or final)."""
        path, _ = await self._save_frame(
            pending.frame,
            f"{pending.step}_{suffix}",
            timestamp=pending.timestamp,
            monitor=pending.monitor,
            monitor_index=pending.monitor_index,
        )
        return path

    async def _handle_key_event(
        self,
        key: Any,
        typ: str,
        *,
        mons: list[dict] | None = None,
        cursor_pos: tuple[float, float] | None = None,
        now: float | None = None,
    ) -> None:
        """Process a key event using the O(1) keyboard-burst state machine.

        Only the first keystroke of a burst encodes ``_first.jpg``. Subsequent
        keystrokes update only the latest raw frame in memory; ``_final.jpg`` is
        encoded once when the burst ends (timeout, rollover, pause, or shutdown).
        """
        if self._note_user_activity() or not self.observer_enabled:
            return  # wait for a fresh frame after waking
        if self.is_sensing_paused() or self._skip():
            return

        monitors = mons if mons is not None else getattr(self, "_mons", [])
        if cursor_pos is None:
            x, y = mouse.Controller().position
        else:
            x, y = cursor_pos
        idx = self._mon_for(x, y, monitors)
        if idx is None:
            return

        log = logging.getLogger("Screen")
        log.info(f"Key {typ}: {str(key)} on monitor {idx}")

        step = f"key_{typ}({str(key)})"
        await self.update_queue.put(Update(content=step, content_type="input_text"))

        async with self._key_activity_lock:
            async with self._frame_lock:
                frame = self._frames.get(idx)
                frame_timestamp = self._frame_timestamps.get(idx)
            if frame is None:
                return

            monitor = (
                monitors[idx - self._MON_START]
                if 0 <= idx - self._MON_START < len(monitors)
                else None
            )
            directive = self._state_machine.on_key_press(
                step=step,
                frame=frame,
                timestamp=frame_timestamp,
                monitor=monitor,
                monitor_index=idx,
                now=now,
            )

            if directive.flush_previous is not None:
                final_path = await self._save_pending_key_frame(
                    directive.flush_previous, "final"
                )
                log.info(
                    f"Keyboard session rolled over, saved final screenshot: {final_path}"
                )

            if directive.first_frame is not None:
                first_path = await self._save_pending_key_frame(
                    directive.first_frame, "first"
                )
                log.info(
                    f"Started new keyboard session, saved first screenshot: {first_path}"
                )

    async def _check_keyboard_timeout(self, now: float | None = None) -> str | None:
        """Flush the pending final keyboard frame if the active burst timed out."""
        state_machine = getattr(self, "_state_machine", None)
        if state_machine is None:
            return None
        async with self._key_activity_lock:
            pending = state_machine.check_key_timeout(now=now)
            if pending is None:
                return None
            final_path = await self._save_pending_key_frame(pending, "final")
            logging.getLogger("Screen").info(
                f"Keyboard session ended, saved final screenshot: {final_path}"
            )
            return final_path

    async def _flush_keyboard_session(self) -> str | None:
        """Flush any active keyboard burst's final raw frame (used on shutdown/pause)."""
        state_machine = getattr(self, "_state_machine", None)
        if state_machine is None:
            return None
        async with self._key_activity_lock:
            pending = state_machine.flush_key_session()
            if pending is None:
                return None
            final_path = await self._save_pending_key_frame(pending, "final")
            logging.getLogger("Screen").info(
                f"Flushed keyboard session final screenshot: {final_path}"
            )
            return final_path

    async def capture_all_monitor_snapshots(self) -> list[MonitorSnapshot]:
        """Save the latest buffered frame for every connected display.

        These reference frames are captured once at an observer-call boundary.
        Event screenshots remain a separate, historical timeline, avoiding the
        cost of saving every monitor for every input event.
        """
        try:
            cursor_x, cursor_y = mouse.Controller().position
        except Exception:
            cursor_x = cursor_y = float("nan")

        capture_group_id = str(time.time_ns())
        pending: list[tuple[int, dict, Any, str | None, bool, bool, int]] = []
        async with self._frame_lock:
            monitors = list(self._mons)
            cursor_index = self._mon_for(cursor_x, cursor_y, monitors)
            active_index = self._last_active_click_monitor_idx
            topology_generation = getattr(self, "_topology_generation", 0)
            frame_timestamps = getattr(self, "_frame_timestamps", {})

            for monitor_index, monitor in enumerate(monitors, start=1):
                frame = self._frames.get(monitor_index)
                if frame is None:
                    continue
                pending.append(
                    (
                        monitor_index,
                        monitor,
                        frame,
                        frame_timestamps.get(monitor_index),
                        monitor_index == cursor_index,
                        monitor_index == active_index,
                        topology_generation,
                    )
                )

        snapshots: list[MonitorSnapshot] = []
        for (
            monitor_index,
            monitor,
            frame,
            timestamp,
            cursor_here,
            last_interaction_here,
            topology_generation,
        ) in pending:
            try:
                path, saved_timestamp = await self._save_frame(
                    frame,
                    "current_reference",
                    timestamp=timestamp,
                    monitor=monitor,
                    monitor_index=monitor_index,
                )
            except Exception as exc:
                logging.getLogger("Screen").warning(
                    "Could not save current reference for monitor %s: %s",
                    monitor_index,
                    exc,
                )
                continue
            snapshots.append(
                MonitorSnapshot(
                    image_path=path,
                    timestamp=saved_timestamp,
                    monitor_id=self._monitor_id(monitor, monitor_index),
                    monitor_index=monitor_index,
                    left=int(monitor["left"]),
                    top=int(monitor["top"]),
                    width=int(monitor["width"]),
                    height=int(monitor["height"]),
                    is_primary=bool(monitor.get("is_primary", monitor_index == 1)),
                    cursor_here=cursor_here,
                    last_interaction_here=last_interaction_here,
                    topology_generation=topology_generation,
                    capture_group_id=capture_group_id,
                )
            )
        return snapshots

    async def _process_and_emit(
        self,
        before_path: str,
        after_path: str,
        action: str,
        ev: dict,
    ) -> None:
        if "scroll" in action:
            # Include scroll delta information
            scroll_info = ev.get("scroll", (0, 0))
            step = f"scroll({ev['position'][0]:.1f}, {ev['position'][1]:.1f}, dx={scroll_info[0]:.2f}, dy={scroll_info[1]:.2f})"
            await self.update_queue.put(Update(content=step, content_type="input_text"))
        elif "click" in action:
            step = f"{action}({ev['position'][0]:.1f}, {ev['position'][1]:.1f})"
            await self.update_queue.put(Update(content=step, content_type="input_text"))
        else:
            step = f"{action}({ev['text']})"
            await self.update_queue.put(Update(content=step, content_type="input_text"))

    def set_observer_enabled(self, enabled: bool) -> None:
        """Control action recording and idle callbacks independently of capture."""
        self.observer_enabled = enabled
        self._pending_event = None
        if self._debounce_handle:
            self._debounce_handle.cancel()
            self._debounce_handle = None
        state_machine = getattr(self, "_state_machine", None)
        if state_machine is not None:
            state_machine.clear_key_session()
        self.reset_idle_timer()

    async def set_screen_history_enabled(self, enabled: bool) -> None:
        async with self._screen_history_lock:
            if enabled:
                if self._screen_history is None:
                    self._screen_history = ScreenHistory.from_env(enabled=True)
                history_interval = getattr(
                    self, "_screen_history_interval_seconds", None
                )
                if self._screen_history is not None and history_interval is not None:
                    self._screen_history.interval = history_interval
            else:
                history, self._screen_history = self._screen_history, None
                if history is not None:
                    await history.stop()

    async def _worker_wrapper(self) -> None:
        try:
            await super()._worker_wrapper()
        finally:
            if self._screen_history is not None:
                await self._screen_history.stop()

    async def stop(self) -> None:
        """Stop the observer and clean up resources."""
        await super().stop()
        if getattr(self, "_screen_history", None) is not None:
            await self._screen_history.stop()

        # Clean up frame objects
        async with self._frame_lock:
            for frame in self._frames.values():
                if frame is not None:
                    del frame
            self._frames.clear()
            getattr(self, "_frame_timestamps", {}).clear()

        # Force garbage collection
        await self._run_in_thread(gc.collect)

        # Shutdown thread pool
        if hasattr(self, "_thread_pool"):
            self._thread_pool.shutdown(wait=True)

    # ─────────────────────────────── skip guard & app/window exclusion
    def _skip(self) -> bool:
        guard = getattr(self, "_guard", None)
        if guard and _is_app_visible(guard):
            return True
        exclusion_filter = getattr(self, "_exclusion_filter", None)
        if exclusion_filter is not None and not exclusion_filter.is_empty:
            provider = getattr(self, "_active_window_provider", get_active_window_info)
            try:
                active_window = provider()
            except Exception:
                active_window = None
            if exclusion_filter.is_excluded(active_window):
                return True
        return False

    def _publish_history_frames(self, frames: list[HistoryFrame]) -> None:
        history = self._screen_history
        if history is None or self.is_sensing_paused() or self._skip():
            return
        history.submit(frames)

    # ─────────────────────────────── inspect current frame screenshot
    async def _inspect(self) -> tuple[str, str]:
        """Capture the best available current screen and return its path.

        A prompt can arrive before the first click or scroll establishes an
        active monitor. In that case, prefer the monitor under the cursor and
        then fall back to any captured frame. If the capture loop has not
        produced a frame yet, return an empty result so callers can continue
        without screen context.
        """
        async with self._frame_lock:
            idx = self._last_active_click_monitor_idx
            bf = self._frames.get(idx) if idx is not None else None

            if bf is None and self._mons:
                try:
                    x, y = mouse.Controller().position
                    idx = self._mon_for(x, y, self._mons)
                    bf = self._frames.get(idx)
                except Exception as exc:
                    logging.getLogger("Screen").debug(
                        "Could not determine the monitor under the cursor: %s", exc
                    )

            if bf is None:
                available = next(
                    (
                        (monitor_idx, frame)
                        for monitor_idx, frame in self._frames.items()
                        if frame is not None
                    ),
                    None,
                )
                if available is not None:
                    idx, bf = available

            if bf is None:
                logging.getLogger("Screen").debug(
                    "No captured frame is available for inspection yet."
                )
                return "", ""

            monitor_position = idx - self._MON_START if idx is not None else -1
            monitor = (
                self._mons[monitor_position]
                if 0 <= monitor_position < len(self._mons)
                else None
            )
            frame_timestamp = getattr(self, "_frame_timestamps", {}).get(idx)
            path, ts = await self._save_frame(
                bf,
                "inspect",
                timestamp=frame_timestamp,
                monitor=monitor,
                monitor_index=idx,
            )
            print(f"[INSPECT] saved current frame to: {path} at {ts}")
            return path, ts

    async def capture_for_hotkey(self) -> tuple[str, str]:
        """Capture the monitor currently under the cursor and save to hotkey dir.

        Uses the cursor's live position (not the last-click monitor) so the
        capture always reflects the display the user is actively looking at
        when they press Cmd+Shift+Space.

        Returns ``(image_path, timestamp)`` on success, ``("", "")`` on failure.
        """
        self._note_user_activity()
        # Get cursor position synchronously — mouse.Controller().position is fast.
        x, y = mouse.Controller().position
        monitors = getattr(self, "_mons", [])
        cursor_monitor_index = self._mon_for(x, y, monitors)
        cursor_monitor = (
            monitors[cursor_monitor_index - self._MON_START]
            if cursor_monitor_index is not None
            else None
        )

        # Retina-aware, fresh capture. Unlike the rolling mss buffer, Quartz
        # returns the physical backing pixels instead of macOS logical points.
        if _IS_MACOS:
            ts = f"{time.time():.5f}"
            monitor_tag = ""
            if cursor_monitor is not None and cursor_monitor_index is not None:
                monitor_tag = (
                    f"monitor-{self._monitor_id(cursor_monitor, cursor_monitor_index)}_"
                    f"index-{cursor_monitor_index}_"
                )
            native_path = os.path.join(
                self._hotkey_dir, f"{ts}_{monitor_tag}hotkey.png"
            )
            if await self._run_in_thread(
                _save_native_display_at_point, x, y, native_path
            ):
                print(
                    f"[HOTKEY CAPTURE] saved native display to: {native_path} at {ts}"
                )
                if self._on_hotkey_callback:
                    asyncio.create_task(
                        self._on_hotkey_callback(image_path=native_path, timestamp=ts)
                    )
                return native_path, ts

        async with self._frame_lock:
            if self._mons:
                idx = cursor_monitor_index
            elif self._last_active_click_monitor_idx is not None:
                idx = self._last_active_click_monitor_idx
            else:
                return "", ""

            frame = self._frames.get(idx)
            if frame is None:
                return "", ""

            path, ts = await self._save_frame(
                frame,
                "hotkey",
                target_dir=self._hotkey_dir,
                lossless=True,
                timestamp=getattr(self, "_frame_timestamps", {}).get(idx),
                monitor=cursor_monitor,
                monitor_index=idx,
            )

        print(f"[HOTKEY CAPTURE] saved to: {path} at {ts}")

        if self._on_hotkey_callback:
            asyncio.create_task(self._on_hotkey_callback(image_path=path, timestamp=ts))

        return path, ts

    # ─────────────────────────────── get last active click time
    def seconds_since_activity(self) -> float:
        """Combine local timer resets with aggregate activity, without adding actions."""
        local_idle = max(0.0, time.time() - self._last_active_click_time)
        system_idle = self._activity_monitor.system_idle_seconds
        return local_idle if system_idle is None else min(local_idle, system_idle)

    # ─────────────────────────────── main async worker
    async def _worker(self) -> None:  # overrides base class
        log = logging.getLogger("Screen")
        if self.debug:
            logging.basicConfig(
                level=logging.INFO,
                format="%(asctime)s [Screen] %(message)s",
                datefmt="%H:%M:%S",
            )
        else:
            log.addHandler(logging.NullHandler())
            log.propagate = False

        loop = asyncio.get_running_loop()

        # ------------------------------------------------------------------
        # macOS isolates native grabs; other platforms retain threaded MSS.
        # ------------------------------------------------------------------
        async with self._capture_backend() as grab_frame:
            mons = await self._run_in_thread(self._enumerate_monitors)
            # Expose monitor list so capture_for_hotkey() can resolve cursor position.
            self._mons = mons

            # ---- mouse callbacks (pynput is sync → schedule into loop) ----
            def schedule_event(x: float, y: float, typ: str):
                asyncio.run_coroutine_threadsafe(mouse_event(x, y, typ), loop)

            def schedule_scroll_event(x: float, y: float, dx: float, dy: float):
                asyncio.run_coroutine_threadsafe(scroll_event(x, y, dx, dy), loop)

            def schedule_key_event(key, typ: str):
                asyncio.run_coroutine_threadsafe(key_event(key, typ), loop)

            # ---- Cmd+Shift+Space global hot-key ----------------------------
            # GlobalHotKeys uses CGEventTap on macOS, which requires Input
            # Monitoring permission. If that permission is missing, macOS sends
            # SIGKILL to the process — a Python try/except cannot catch this.
            # Disabled by default; use POST /hotkey/capture as the safe fallback.
            hotkey_listener = None
            if self._enable_global_hotkey:
                try:

                    def _on_hotkey_press():
                        asyncio.run_coroutine_threadsafe(
                            self.capture_for_hotkey(), loop
                        )

                    hotkey_listener = keyboard.GlobalHotKeys(
                        {"<cmd>+<shift>+<space>": _on_hotkey_press}
                    )
                    hotkey_listener.start()
                    log.info("Hot-key listener started (Cmd+Shift+Space)")
                except Exception as exc:
                    log.warning(
                        f"Could not start hot-key listener: {exc}. "
                        "Use POST /hotkey/capture as a fallback."
                    )
            else:
                log.info(
                    "Global hot-key listener disabled (enable_global_hotkey=False). "
                    "Use POST /hotkey/capture to trigger captures."
                )
            # ----------------------------------------------------------------

            mouse_listener = mouse.Listener(
                on_click=lambda x, y, btn, prs: (
                    schedule_event(x, y, f"click_{btn.name}") if prs else None
                ),
                on_scroll=lambda x, y, dx, dy: schedule_scroll_event(x, y, dx, dy),
            )
            key_listener = keyboard.Listener(
                on_press=lambda key: schedule_key_event(key, "press"),
            )
            # ---- nested helper inside the async context ----
            async def flush():
                if self._pending_event is None:
                    return
                if not self.observer_enabled or self._skip():
                    self._pending_event = None
                    return

                ev = self._pending_event
                print(
                    # f"[FLUSH] [{ev['eid']}] processing event: {ev['type']} at {ev['position']} on monitor {ev['mon']}"
                )
                try:
                    aft = await grab_frame(mons[ev["mon"] - 1])
                    after_timestamp = f"{time.time():.5f}"
                except Exception as e:
                    # print(f"[FLUSH] [{ev['eid']}] failed to capture after frame: {e}")
                    if self.debug:
                        logging.getLogger("Screen").error(
                            f"Failed to capture after frame: {e}"
                        )
                    if self._pending_event is ev:
                        self._pending_event = None
                    return

                # A display refresh (or a newer input event) may have invalidated
                # this event while the screen grab was running.
                if self._pending_event is not ev:
                    return

                if "scroll" in ev["type"]:
                    scroll_info = ev.get("scroll", (0, 0))
                    step = f"scroll({ev['position'][0]:.1f}, {ev['position'][1]:.1f}, dx={scroll_info[0]:.2f}, dy={scroll_info[1]:.2f})"
                else:
                    step = f"{ev['type']}({ev['position'][0]:.1f}, {ev['position'][1]:.1f})"

                bef_path, _ = await self._save_frame(
                    ev["before"],
                    f"{step}_before",
                    timestamp=ev.get("before_timestamp"),
                    monitor=ev["monitor"],
                    monitor_index=ev["mon"],
                )
                aft_path, _ = await self._save_frame(
                    aft,
                    f"{step}_after",
                    timestamp=after_timestamp,
                    monitor=ev["monitor"],
                    monitor_index=ev["mon"],
                )
                await self._process_and_emit(bef_path, aft_path, ev["type"], ev)

                log.info(f"{ev['type']} captured on monitor {ev['mon']}")
                print(
                    # f"[FLUSH] [{ev['eid']}] completed event: {ev['type']} at {ev['position']} on monitor {ev['mon']}"
                )
                if self._pending_event is ev:
                    self._pending_event = None

            def debounce_flush():
                # callback from loop.call_later → must create task
                asyncio.create_task(flush())

            # ---- keyboard event reception ----
            async def key_event(key, typ: str):
                await self._handle_key_event(key, typ, mons=mons)

            # ---- scroll event reception ----
            async def scroll_event(x: float, y: float, dx: float, dy: float):
                if self._note_user_activity() or not self.observer_enabled:
                    return  # wait for a fresh frame after waking
                # Apply scroll filtering
                async with self._scroll_lock:
                    if not self._should_log_scroll(x, y, dx, dy):
                        if self.debug:
                            log.info(f"Scroll filtered out: dx={dx:.2f}, dy={dy:.2f}")
                        return

                idx = self._mon_for(x, y, mons)
                if idx is None:
                    return

                mon = mons[idx - self._MON_START]
                x = x - mon["left"]
                y = y - mon["top"]
                eid = time.time_ns()
                self._last_active_click_monitor_idx = idx

                # Only log significant scroll movements
                scroll_magnitude = (dx**2 + dy**2) ** 0.5
                if scroll_magnitude < 1.0:  # Very small scrolls
                    if self.debug:
                        log.info(f"Scroll too small: magnitude={scroll_magnitude:.2f}")
                    return

                log.info(
                    f"Scroll @({x:7.1f},{y:7.1f}) dx={dx:.2f} dy={dy:.2f} → mon={idx}"
                )

                if self._skip():
                    return

                async with self._frame_lock:
                    bf = self._frames.get(idx)
                    if bf is None:
                        return
                    self._pending_event = {
                        "type": "scroll",
                        "position": (x, y),
                        "mon": idx,
                        "monitor": dict(mon),
                        "before": bf,
                        "before_timestamp": getattr(self, "_frame_timestamps", {}).get(
                            idx
                        ),
                        "scroll": (dx, dy),
                        "eid": eid,
                    }

                # Process event immediately
                await flush()

            # ---- mouse event reception ----
            async def mouse_event(x: float, y: float, typ: str):
                if self._note_user_activity() or not self.observer_enabled:
                    return  # wait for a fresh frame after waking
                idx = self._mon_for(x, y, mons)
                if idx is None:
                    return
                mon = mons[idx - self._MON_START]
                x = x - mon["left"]
                y = y - mon["top"]
                # if self._pending_event is not None:
                #     print(
                #         f"[MOUSE EVENT] [{self._pending_event['eid']}] pending event exists on monitor {self._pending_event['mon']}"
                #     )
                # await flush()
                eid = time.time_ns()
                # print(
                #     f"[MOUSE EVENT] [{eid}] {typ} at ({x}, {y}) on monitor {idx}, mon width={mon['width']}, height={mon['height']}"
                # )
                # update last active click time
                self._last_active_click_monitor_idx = idx
                log.info(
                    f"{typ:<6} @({x:7.1f},{y:7.1f}) → mon={idx}   {'(guarded)' if self._skip() else ''}"
                )
                if self._skip():
                    return

                async with self._frame_lock:
                    bf = self._frames.get(idx)
                    if bf is None:
                        return
                    self._pending_event = {
                        "type": typ,
                        "position": (x, y),
                        "mon": idx,
                        "monitor": dict(mon),
                        "before": bf,
                        "before_timestamp": getattr(self, "_frame_timestamps", {}).get(
                            idx
                        ),
                        "eid": eid,
                    }

                # Process event immediately instead of using debounce
                # await flush()
                # debounce
                if self._debounce_handle:
                    self._debounce_handle.cancel()
                    self._debounce_handle = None

                self._debounce_handle = loop.call_later(
                    self._debounce_sec, debounce_flush
                )

            # Callbacks may fire synchronously on start. All handlers must exist.
            mouse_listener.start()
            key_listener.start()

            # ---- main capture loop ----
            log.info(f"Screen observer started — guarding {self._guard or '∅'}")
            frame_count = 0
            was_sensing_paused = False
            last_monitor_refresh = time.monotonic()

            while self._running:  # flag from base class
                t0 = time.time()

                activity_paused = self._activity_monitor.refresh()
                pending_on_activity_pause = self._state_machine.sync_activity_pause(
                    activity_paused, self._activity_monitor.reason
                )
                if pending_on_activity_pause is not None:
                    await self._save_pending_key_frame(
                        pending_on_activity_pause, "final"
                    )

                sensing_paused = self.is_sensing_paused()
                if sensing_paused:
                    if not was_sensing_paused:
                        log.info(
                            "Screen observer paused (%s)",
                            self.pause_reason,
                        )
                        await self._flush_keyboard_session()
                        self._pending_event = None
                        if self._debounce_handle:
                            self._debounce_handle.cancel()
                            self._debounce_handle = None
                        async with self._frame_lock:
                            self._frames.clear()
                            self._frame_timestamps.clear()
                        self._frame_differ.reset()
                        self._last_diff_results.clear()
                    was_sensing_paused = True
                    await asyncio.sleep(1.0)
                    continue
                if was_sensing_paused:
                    log.info("Screen observer resumed cleanly")
                    self._frame_differ.reset()
                    self._last_diff_results.clear()
                was_sensing_paused = False

                # Skip capture, diffing, and indexing while an excluded app/window is active
                if self._skip():
                    await self._flush_keyboard_session()
                    async with self._frame_lock:
                        self._frames.clear()
                        self._frame_timestamps.clear()
                    self._frame_differ.reset()
                    self._last_diff_results.clear()
                    dt = time.time() - t0
                    await asyncio.sleep(
                        max(0.0, (self._capture_interval_ms / 1000.0) - dt)
                    )
                    continue

                if (
                    time.monotonic() - last_monitor_refresh
                    >= self._monitor_refresh_sec
                ):
                    try:
                        mons, _ = await self._refresh_monitor_topology(mons)
                    except Exception as exc:
                        # A topology probe can race with the OS while a display
                        # is connecting. Keep the last known-good list and retry.
                        log.warning("Could not refresh display topology: %s", exc)
                    last_monitor_refresh = time.monotonic()

                # refresh 'before' buffers
                history_frames = []
                for idx, m in enumerate(mons, 1):
                    old_frame = None
                    async with self._frame_lock:
                        old_frame = self._frames.get(idx)

                    # macOS can recover a stalled grab on the next cycle.
                    try:
                        frame = await grab_frame(m)
                    except Exception as e:
                        if self.debug:
                            logging.getLogger("Screen").error(
                                f"Failed to capture frame: {e}"
                            )
                        continue

                    try:
                        diff_result = await self._run_in_thread(
                            self._frame_differ.check_frame, idx, frame
                        )
                        self._last_diff_results[idx] = diff_result
                    except Exception:
                        diff_result = None

                    async with self._frame_lock:
                        self._frames[idx] = frame
                        # Accumulate changes between ticks without retaining images.
                        if diff_result is None or diff_result.changed_cells:
                            self.visual_revision += 1
                        self._frame_timestamps[idx] = f"{time.time():.5f}"
                        if self._screen_history is not None and (
                            diff_result is None
                            or self._frame_differ.min_change_ratio <= 0.0
                            or diff_result.exceeds(self._frame_differ.min_change_ratio)
                        ):
                            history_frames.append(
                                HistoryFrame(
                                    frame=frame,
                                    timestamp=float(self._frame_timestamps[idx]),
                                    monitor_id=self._monitor_id(m, idx),
                                )
                            )

                    # Explicitly delete old frame to free memory
                    if old_frame is not None:
                        del old_frame

                    frame_count += 1

                    # Force garbage collection every 30 frames to prevent memory buildup
                    if frame_count % self._MEMORY_CLEANUP_INTERVAL == 0:
                        await self._run_in_thread(gc.collect)

                self._publish_history_frames(history_frames)

                # Check for keyboard session timeout (encodes _final.jpg once)
                await self._check_keyboard_timeout()

                # Check for idle state
                if self.seconds_since_activity() <= self._idle_timeout:
                    self._idle_triggered = False
                elif (
                    self.observer_enabled
                    and not self.is_sensing_paused()
                    and not self._skip()
                    and not self._idle_triggered
                ):
                    self._idle_triggered = True
                    log.info("Idle state detected.")
                    image_path, timestamp = await self._inspect()
                    if self._on_idle_callback:
                        asyncio.create_task(
                            self._on_idle_callback(
                                image_path=image_path, timestamp=timestamp
                            )
                        )

                # fps throttle
                dt = time.time() - t0
                await asyncio.sleep(
                    max(0.0, (self._capture_interval_ms / 1000.0) - dt)
                )

            # shutdown
            mouse_listener.stop()
            print("[SCREEN OBSERVER] stopping mouse listener")
            key_listener.stop()
            if hotkey_listener is not None:
                hotkey_listener.stop()

            # Final flush of any remaining keyboard session (encodes _final.jpg once)
            await self._flush_keyboard_session()

            # if self._debounce_handle:
            #     self._debounce_handle.cancel()
