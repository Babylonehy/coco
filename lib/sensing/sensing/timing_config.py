"""Validated configuration schema and persistence for sensing timing intervals."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any, Literal

from py_utils.logging import init_logger
from pydantic import BaseModel, ConfigDict, Field, field_validator

logger = init_logger(__name__)

TimingUnit = Literal["ms", "seconds"]


class TimingIntervalSpec(BaseModel):
    """Metadata describing one configurable timing interval."""

    key: str
    label: str
    description: str
    group: Literal["capture", "input", "inactivity"]
    unit: TimingUnit
    default: int | float
    min_value: int | float
    max_value: int | float
    step: int | float


TIMING_INTERVAL_SPECS: tuple[TimingIntervalSpec, ...] = (
    TimingIntervalSpec(
        key="capture_frame_interval_ms",
        label="Screen capture frame interval",
        description="Minimum time between background screen frame grabs (200 ms = 5 FPS).",
        group="capture",
        unit="ms",
        default=200,
        min_value=100,
        max_value=5000,
        step=50,
    ),
    TimingIntervalSpec(
        key="observer_interval_seconds",
        label="Observer check interval",
        description="How often Coco runs time-driven screen observation while you are active.",
        group="capture",
        unit="seconds",
        default=60.0,
        min_value=1.0,
        max_value=600.0,
        step=1.0,
    ),
    TimingIntervalSpec(
        key="streamer_check_interval_seconds",
        label="Streamer segmentation interval",
        description="How often buffered actions are checked and segmented in the background.",
        group="capture",
        unit="seconds",
        default=20.0,
        min_value=2.0,
        max_value=300.0,
        step=1.0,
    ),
    TimingIntervalSpec(
        key="monitor_refresh_interval_ms",
        label="Display topology poll interval",
        description="How often Coco checks for connected, removed, or rearranged displays.",
        group="capture",
        unit="ms",
        default=2000,
        min_value=500,
        max_value=30000,
        step=500,
    ),
    TimingIntervalSpec(
        key="screen_history_interval_seconds",
        label="Screenshot history sampling interval",
        description="How often frames are sampled for searchable local screenshot history.",
        group="capture",
        unit="seconds",
        default=5.0,
        min_value=1.0,
        max_value=300.0,
        step=1.0,
    ),
    TimingIntervalSpec(
        key="event_debounce_ms",
        label="Click event debounce",
        description="Delay after a click before capturing the post-action screenshot.",
        group="input",
        unit="ms",
        default=2000,
        min_value=100,
        max_value=10000,
        step=100,
    ),
    TimingIntervalSpec(
        key="keyboard_session_timeout_ms",
        label="Keyboard session timeout",
        description="Typing pause before finalizing a grouped keyboard capture session.",
        group="input",
        unit="ms",
        default=2000,
        min_value=250,
        max_value=30000,
        step=250,
    ),
    TimingIntervalSpec(
        key="scroll_debounce_ms",
        label="Scroll event debounce",
        description="Minimum time between recorded scroll events to avoid noise.",
        group="input",
        unit="ms",
        default=500,
        min_value=100,
        max_value=5000,
        step=50,
    ),
    TimingIntervalSpec(
        key="inactivity_timeout_seconds",
        label="Inactivity pause timeout",
        description="Time without input before Coco treats the user as paused.",
        group="inactivity",
        unit="seconds",
        default=60.0,
        min_value=10.0,
        max_value=1800.0,
        step=5.0,
    ),
    TimingIntervalSpec(
        key="sensing_sleep_timeout_seconds",
        label="Sensing sleep timeout",
        description="System idle duration before suspending background screen capture.",
        group="inactivity",
        unit="seconds",
        default=300.0,
        min_value=30.0,
        max_value=3600.0,
        step=30.0,
    ),
)

_INT_FIELDS = (
    "capture_frame_interval_ms",
    "monitor_refresh_interval_ms",
    "event_debounce_ms",
    "keyboard_session_timeout_ms",
    "scroll_debounce_ms",
)

_FLOAT_FIELDS = (
    "observer_interval_seconds",
    "streamer_check_interval_seconds",
    "screen_history_interval_seconds",
    "inactivity_timeout_seconds",
    "sensing_sleep_timeout_seconds",
)


def _reject_non_strict_int(value: Any) -> Any:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("must be an integer")
    return value


def _reject_non_finite_number(value: Any) -> Any:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("must be a finite number")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ValueError("must be a finite number")
    return numeric


class TimingIntervalsConfig(BaseModel):
    """Validated timing intervals for sensing and backend services."""

    model_config = ConfigDict(extra="forbid")

    capture_frame_interval_ms: int = Field(default=200, ge=100, le=5000)
    observer_interval_seconds: float = Field(default=60.0, ge=1.0, le=600.0)
    streamer_check_interval_seconds: float = Field(default=20.0, ge=2.0, le=300.0)
    monitor_refresh_interval_ms: int = Field(default=2000, ge=500, le=30000)
    screen_history_interval_seconds: float = Field(default=5.0, ge=1.0, le=300.0)
    event_debounce_ms: int = Field(default=2000, ge=100, le=10000)
    keyboard_session_timeout_ms: int = Field(default=2000, ge=250, le=30000)
    scroll_debounce_ms: int = Field(default=500, ge=100, le=5000)
    inactivity_timeout_seconds: float = Field(default=60.0, ge=10.0, le=1800.0)
    sensing_sleep_timeout_seconds: float = Field(default=300.0, ge=30.0, le=3600.0)

    @field_validator(*_INT_FIELDS, mode="before")
    @classmethod
    def _validate_int_fields(cls, value: Any) -> Any:
        return _reject_non_strict_int(value)

    @field_validator(*_FLOAT_FIELDS, mode="before")
    @classmethod
    def _validate_float_fields(cls, value: Any) -> Any:
        return _reject_non_finite_number(value)


class TimingIntervalsUpdate(BaseModel):
    """Partial or full update payload for timing intervals."""

    model_config = ConfigDict(extra="forbid")

    capture_frame_interval_ms: int | None = Field(default=None, ge=100, le=5000)
    observer_interval_seconds: float | None = Field(default=None, ge=1.0, le=600.0)
    streamer_check_interval_seconds: float | None = Field(default=None, ge=2.0, le=300.0)
    monitor_refresh_interval_ms: int | None = Field(default=None, ge=500, le=30000)
    screen_history_interval_seconds: float | None = Field(default=None, ge=1.0, le=300.0)
    event_debounce_ms: int | None = Field(default=None, ge=100, le=10000)
    keyboard_session_timeout_ms: int | None = Field(default=None, ge=250, le=30000)
    scroll_debounce_ms: int | None = Field(default=None, ge=100, le=5000)
    inactivity_timeout_seconds: float | None = Field(default=None, ge=10.0, le=1800.0)
    sensing_sleep_timeout_seconds: float | None = Field(default=None, ge=30.0, le=3600.0)

    @field_validator(*_INT_FIELDS, mode="before")
    @classmethod
    def _validate_optional_int_fields(cls, value: Any) -> Any:
        if value is None:
            return None
        return _reject_non_strict_int(value)

    @field_validator(*_FLOAT_FIELDS, mode="before")
    @classmethod
    def _validate_optional_float_fields(cls, value: Any) -> Any:
        if value is None:
            return None
        return _reject_non_finite_number(value)


class TimingIntervalsResponse(BaseModel):
    """HTTP response envelope returning live intervals, defaults, and bounds specs."""

    intervals: TimingIntervalsConfig
    defaults: TimingIntervalsConfig
    specs: list[TimingIntervalSpec]


def build_timing_intervals_response(
    config: TimingIntervalsConfig,
) -> TimingIntervalsResponse:
    """Build a complete timing intervals response payload."""
    return TimingIntervalsResponse(
        intervals=config,
        defaults=TimingIntervalsConfig(),
        specs=list(TIMING_INTERVAL_SPECS),
    )


def default_timing_config_path() -> Path:
    """Resolve the persisted timing intervals JSON file path."""
    override = os.environ.get("COCO_TIMING_CONFIG_PATH", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".coco" / "timing-intervals.json"


class TimingConfigStore:
    """Atomic JSON persistence for ``TimingIntervalsConfig``."""

    def __init__(self, path: Path | str | None = None) -> None:
        self._explicit_path = Path(path).expanduser() if path is not None else None

    @property
    def path(self) -> Path:
        return self._explicit_path or default_timing_config_path()

    def load(
        self, fallback: TimingIntervalsConfig | None = None
    ) -> TimingIntervalsConfig:
        """Load persisted intervals, falling back safely to defaults on error."""
        base = fallback or TimingIntervalsConfig()
        target = self.path
        if not target.exists():
            return base
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("Timing intervals config must be a JSON object")
            merged = base.model_dump()
            for key, value in raw.items():
                if key in merged:
                    merged[key] = value
            return TimingIntervalsConfig.model_validate(merged)
        except Exception as exc:
            logger.warning(
                "Could not load timing intervals from %s (%s); using defaults.",
                target,
                exc,
            )
            return base

    def save(self, config: TimingIntervalsConfig) -> TimingIntervalsConfig:
        """Atomically persist validated timing intervals to disk."""
        validated = TimingIntervalsConfig.model_validate(config.model_dump())
        target = self.path
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(f"{target.suffix}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(validated.model_dump(), indent=2) + "\n")
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        os.replace(tmp, target)
        return validated

    def reset(self) -> TimingIntervalsConfig:
        """Reset persisted intervals back to defaults."""
        return self.save(TimingIntervalsConfig())
