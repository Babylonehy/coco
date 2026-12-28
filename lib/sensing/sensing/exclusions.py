"""Configurable app/window exclusion filtering for sensing capture and indexing."""

from __future__ import annotations

import fnmatch
import os
import sys
import threading
from collections.abc import Iterable
from dataclasses import dataclass

_IS_MACOS = sys.platform == "darwin"


@dataclass(frozen=True)
class WindowInfo:
    """Metadata describing the active/frontmost application window."""

    app_name: str = ""
    bundle_id: str | None = None
    window_title: str = ""


def _parse_csv_env(name: str) -> list[str]:
    raw = os.environ.get(name, "")
    return [item.strip() for item in raw.split(",") if item.strip()]


def _normalize_patterns(values: Iterable[str] | None) -> list[str]:
    if not values:
        return []
    seen: set[str] = set()
    normalized: list[str] = []
    for raw in values:
        item = str(raw).strip()
        if not item:
            continue
        key = item.lower()
        if key not in seen:
            seen.add(key)
            normalized.append(item)
    return normalized


class AppExclusionFilter:
    """Matches windows against configurable excluded apps, bundle IDs, and titles.

    Matching rules (all case-insensitive):
    - ``excluded_apps``: exact match or glob pattern (``*``, ``?``) against
      ``window.app_name``.
    - ``excluded_bundle_ids``: exact match or glob pattern against
      ``window.bundle_id``.
    - ``excluded_window_titles``: substring match or glob pattern against
      ``window.window_title``.
    """

    def __init__(
        self,
        *,
        excluded_apps: Iterable[str] | None = None,
        excluded_bundle_ids: Iterable[str] | None = None,
        excluded_window_titles: Iterable[str] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._excluded_apps: list[str] = _normalize_patterns(excluded_apps)
        self._excluded_bundle_ids: list[str] = _normalize_patterns(excluded_bundle_ids)
        self._excluded_window_titles: list[str] = _normalize_patterns(
            excluded_window_titles
        )

    @classmethod
    def from_env(
        cls,
        *,
        excluded_apps: Iterable[str] | None = None,
        excluded_bundle_ids: Iterable[str] | None = None,
        excluded_window_titles: Iterable[str] | None = None,
    ) -> AppExclusionFilter:
        apps = list(excluded_apps or []) + _parse_csv_env("COCO_EXCLUDED_APPS")
        bundles = list(excluded_bundle_ids or []) + _parse_csv_env(
            "COCO_EXCLUDED_BUNDLE_IDS"
        )
        titles = list(excluded_window_titles or []) + _parse_csv_env(
            "COCO_EXCLUDED_WINDOW_TITLES"
        )
        return cls(
            excluded_apps=apps,
            excluded_bundle_ids=bundles,
            excluded_window_titles=titles,
        )

    @property
    def is_empty(self) -> bool:
        with self._lock:
            return not (
                self._excluded_apps
                or self._excluded_bundle_ids
                or self._excluded_window_titles
            )

    def update(
        self,
        *,
        excluded_apps: Iterable[str] | None = None,
        excluded_bundle_ids: Iterable[str] | None = None,
        excluded_window_titles: Iterable[str] | None = None,
    ) -> None:
        """Replace configured exclusion lists (omitted fields remain unchanged)."""
        with self._lock:
            if excluded_apps is not None:
                self._excluded_apps = _normalize_patterns(excluded_apps)
            if excluded_bundle_ids is not None:
                self._excluded_bundle_ids = _normalize_patterns(excluded_bundle_ids)
            if excluded_window_titles is not None:
                self._excluded_window_titles = _normalize_patterns(
                    excluded_window_titles
                )

    def to_dict(self) -> dict[str, list[str]]:
        with self._lock:
            return {
                "excluded_apps": list(self._excluded_apps),
                "excluded_bundle_ids": list(self._excluded_bundle_ids),
                "excluded_window_titles": list(self._excluded_window_titles),
            }

    @staticmethod
    def _matches_exact_or_glob(value: str, pattern: str) -> bool:
        v = value.lower()
        p = pattern.lower()
        if any(ch in p for ch in ("*", "?", "[")):
            return fnmatch.fnmatchcase(v, p)
        return v == p

    @staticmethod
    def _matches_substring_or_glob(value: str, pattern: str) -> bool:
        v = value.lower()
        p = pattern.lower()
        if any(ch in p for ch in ("*", "?", "[")):
            return fnmatch.fnmatchcase(v, p)
        return p in v

    def is_excluded(self, window: WindowInfo | None) -> bool:
        """Return True if ``window`` matches any configured exclusion rule."""
        if window is None:
            return False
        with self._lock:
            if window.app_name and any(
                self._matches_exact_or_glob(window.app_name, pat)
                for pat in self._excluded_apps
            ):
                return True
            if window.bundle_id and any(
                self._matches_exact_or_glob(window.bundle_id, pat)
                for pat in self._excluded_bundle_ids
            ):
                return True
            if window.window_title and any(
                self._matches_substring_or_glob(window.window_title, pat)
                for pat in self._excluded_window_titles
            ):
                return True
        return False


def get_active_window_info() -> WindowInfo | None:
    """Best-effort inspection of the frontmost application window.

    Uses Quartz/AppKit on macOS; returns ``None`` safely on platforms without
    a native window-inspection backend.
    """
    if not _IS_MACOS:
        return None

    app_name = ""
    bundle_id: str | None = None
    window_title = ""

    try:
        from AppKit import NSWorkspace  # type: ignore[import-not-found]

        front = NSWorkspace.sharedWorkspace().frontmostApplication()
        if front is not None:
            app_name = str(front.localizedName() or "")
            raw_bundle = front.bundleIdentifier()
            bundle_id = str(raw_bundle) if raw_bundle else None
    except Exception:
        pass

    try:
        import Quartz  # type: ignore[import-not-found]

        opts = (
            Quartz.kCGWindowListOptionOnScreenOnly
            | Quartz.kCGWindowListExcludeDesktopElements
        )
        windows = Quartz.CGWindowListCopyWindowInfo(opts, Quartz.kCGNullWindowID) or []
        for info in windows:
            if info.get("kCGWindowLayer", 0) != 0:
                continue
            owner = str(info.get("kCGWindowOwnerName", "") or "")
            if owner in ("Dock", "WindowServer", "Window Server"):
                continue
            if app_name and owner and owner != app_name:
                continue
            if not app_name:
                app_name = owner
            window_title = str(info.get("kCGWindowName", "") or "")
            break
    except Exception:
        pass

    if not app_name and not bundle_id and not window_title:
        return None
    return WindowInfo(
        app_name=app_name,
        bundle_id=bundle_id,
        window_title=window_title,
    )
