"""Lightweight thread-safe event & pause state machine for sensing.

Decouples synchronous OS input monitoring (keyboard/mouse/hotkey callbacks)
from heavy JPEG encoding and disk I/O:
- Tracks explicit Sleep / manual pause independently from automatic idle /
  display-sleep pause so stray input never accidentally wakes an explicitly
  paused session.
- Tracks active keyboard typing bursts in memory, keeping only the latest raw
  frame so a burst of N keystrokes triggers O(1) JPEG encodes (``_first.jpg``
  on start and ``_final.jpg`` once on timeout, rollover, pause, or shutdown).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal


class PauseReason(StrEnum):
    NONE = "none"
    MANUAL = "manual_pause"
    SLEEP = "sleep"
    USER_IDLE = "user_idle"
    DISPLAY_SLEEP = "display_sleep"


@dataclass
class PendingKeyFrame:
    """In-memory raw frame held until a keyboard burst finishes."""

    step: str
    frame: Any
    timestamp: str | None
    monitor: dict | None
    monitor_index: int


@dataclass(frozen=True)
class KeyEventDirective:
    """Pure state-machine output telling the async worker what I/O (if any) to run."""

    kind: Literal["ignore", "start", "continue", "rollover"]
    first_frame: PendingKeyFrame | None = None
    flush_previous: PendingKeyFrame | None = None


class SensingStateMachine:
    """Thread-safe state machine for pause/resume and keyboard burst batching."""

    def __init__(
        self,
        *,
        keyboard_timeout: float = 2.0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._lock = threading.RLock()
        self._keyboard_timeout = float(keyboard_timeout)
        self._clock = clock

        # Pause state: manual (explicit Sleep / API pause) vs automatic (idle/display)
        self._manual_paused: bool = False
        self._manual_reason: str | None = None
        self._activity_paused: bool = False
        self._activity_reason: str | None = None

        # Keyboard burst state (in-memory only; zero per-keystroke disk I/O)
        self._key_session_active: bool = False
        self._key_started_at: float | None = None
        self._key_last_at: float | None = None
        self._key_monitor_index: int | None = None
        self._key_burst_count: int = 0
        self._pending_key_frame: PendingKeyFrame | None = None

    # ------------------------------------------------------------------
    # Pause / resume state
    # ------------------------------------------------------------------

    @property
    def is_manually_paused(self) -> bool:
        with self._lock:
            return self._manual_paused

    @property
    def is_activity_paused(self) -> bool:
        with self._lock:
            return self._activity_paused

    @property
    def is_paused(self) -> bool:
        with self._lock:
            return self._manual_paused or self._activity_paused

    @property
    def pause_reason(self) -> str | None:
        with self._lock:
            if self._manual_paused:
                return self._manual_reason or PauseReason.SLEEP.value
            if self._activity_paused:
                return self._activity_reason or PauseReason.USER_IDLE.value
            return None

    @property
    def has_active_key_session(self) -> bool:
        with self._lock:
            return self._key_session_active

    @property
    def key_burst_count(self) -> int:
        with self._lock:
            return self._key_burst_count

    def pause(self, reason: str = PauseReason.SLEEP.value) -> PendingKeyFrame | None:
        """Enter explicit pause (e.g. Sleep mode).

        Returns any pending final keyboard frame that should be flushed before
        capture suspends, and resets keyboard burst state cleanly.
        """
        with self._lock:
            self._manual_paused = True
            self._manual_reason = reason
            return self._pop_pending_key_frame_locked()

    def resume(self) -> bool:
        """Exit explicit pause and reset any stale burst state.

        Returns True if the state machine transitioned from paused to active.
        """
        with self._lock:
            was_paused = self._manual_paused or self._activity_paused
            self._manual_paused = False
            self._manual_reason = None
            self._activity_paused = False
            self._activity_reason = None
            self._clear_key_session_locked()
            return was_paused

    def sync_activity_pause(
        self, paused: bool, reason: str | None = None
    ) -> PendingKeyFrame | None:
        """Synchronize automatic idle/display-sleep pause state."""
        with self._lock:
            was_paused = self._activity_paused
            self._activity_paused = paused
            self._activity_reason = reason if paused else None
            if paused and not was_paused:
                return self._pop_pending_key_frame_locked()
            return None

    def note_user_activity(self) -> bool:
        """Record user input.

        Wakes automatic idle/display pause (returning True so callers discard
        the wake-up event and wait for a fresh frame). Never overrides an
        explicit manual/Sleep pause.
        """
        with self._lock:
            if self._manual_paused:
                return True
            if self._activity_paused:
                self._activity_paused = False
                self._activity_reason = None
                return True
            return False

    # ------------------------------------------------------------------
    # Keyboard burst state machine (O(1) JPEG encoding per burst)
    # ------------------------------------------------------------------

    @property
    def keyboard_timeout(self) -> float:
        with self._lock:
            return self._keyboard_timeout

    def set_keyboard_timeout(self, timeout_seconds: float) -> None:
        """Update keyboard burst grouping timeout live without dropping active state."""
        with self._lock:
            self._keyboard_timeout = float(timeout_seconds)

    def on_key_press(
        self,
        *,
        step: str,
        frame: Any,
        timestamp: str | None,
        monitor: dict | None,
        monitor_index: int,
        now: float | None = None,
    ) -> KeyEventDirective:
        """Transition keyboard burst state on a key press.

        - While paused: returns ``ignore``.
        - On the first keystroke of a session: returns ``start`` with
          ``first_frame`` so the caller encodes ``_first.jpg`` once.
        - On subsequent keystrokes within ``keyboard_timeout`` on the same
          monitor: updates only the in-memory pending frame and returns
          ``continue`` (zero JPEG encodes, zero disk writes/deletions).
        - On timeout expiry or monitor switch: returns ``rollover`` with both
          ``flush_previous`` (to encode ``_final.jpg`` once) and ``first_frame``
          for the new session.
        """
        ts = self._clock() if now is None else now
        new_frame = PendingKeyFrame(
            step=step,
            frame=frame,
            timestamp=timestamp,
            monitor=dict(monitor) if monitor is not None else None,
            monitor_index=monitor_index,
        )

        with self._lock:
            if self._manual_paused or self._activity_paused:
                return KeyEventDirective(kind="ignore")

            if not self._key_session_active:
                self._start_key_session_locked(monitor_index, ts)
                return KeyEventDirective(kind="start", first_frame=new_frame)

            timed_out = (
                self._key_last_at is not None
                and (ts - self._key_last_at) > self._keyboard_timeout
            )
            monitor_changed = self._key_monitor_index != monitor_index

            if timed_out or monitor_changed:
                prev = self._pop_pending_key_frame_locked()
                self._start_key_session_locked(monitor_index, ts)
                return KeyEventDirective(
                    kind="rollover",
                    first_frame=new_frame,
                    flush_previous=prev,
                )

            # Same active burst: replace the in-memory raw frame only (no I/O)
            self._key_last_at = ts
            self._key_burst_count += 1
            self._pending_key_frame = new_frame
            return KeyEventDirective(kind="continue")

    def check_key_timeout(self, now: float | None = None) -> PendingKeyFrame | None:
        """If the active keyboard burst has timed out, pop and return its final frame."""
        ts = self._clock() if now is None else now
        with self._lock:
            if not self._key_session_active:
                return None
            if (
                self._key_last_at is not None
                and (ts - self._key_last_at) > self._keyboard_timeout
            ):
                return self._pop_pending_key_frame_locked()
            return None

    def flush_key_session(self) -> PendingKeyFrame | None:
        """Force-end any active keyboard burst and return its pending final frame."""
        with self._lock:
            return self._pop_pending_key_frame_locked()

    def clear_key_session(self) -> None:
        """Discard any pending keyboard burst without flushing."""
        with self._lock:
            self._clear_key_session_locked()

    # ------------------------------------------------------------------
    # Internal helpers (caller holds self._lock)
    # ------------------------------------------------------------------

    def _start_key_session_locked(self, monitor_index: int, now: float) -> None:
        self._key_session_active = True
        self._key_started_at = now
        self._key_last_at = now
        self._key_monitor_index = monitor_index
        self._key_burst_count = 1
        self._pending_key_frame = None

    def _pop_pending_key_frame_locked(self) -> PendingKeyFrame | None:
        pending = self._pending_key_frame
        self._clear_key_session_locked()
        return pending

    def _clear_key_session_locked(self) -> None:
        self._key_session_active = False
        self._key_started_at = None
        self._key_last_at = None
        self._key_monitor_index = None
        self._key_burst_count = 0
        self._pending_key_frame = None
