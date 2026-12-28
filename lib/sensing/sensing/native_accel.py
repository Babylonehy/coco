"""Python wrapper and pure-Python fallback for Rust sensing hot-path ops.

Provides:
- Fast 64x36 grayscale grid frame diffing with configurable normalized region
  masking (e.g. status bar, dock, own app UI), returning ``change_ratio`` and
  ``changed_rect`` for change-ratio gating.
- Fast BGRA/RGB-to-JPEG encoding (releasing the Python GIL when the Rust PyO3
  ``_sensing_native`` extension is built and installed).

When ``_sensing_native`` is not compiled, all operations transparently fall back
to NumPy/Pillow implementations with identical output semantics so tests and dev
environments work out of the box.
"""

from __future__ import annotations

import io
import threading
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from PIL import Image

try:
    import _sensing_native  # type: ignore[import-not-found]
except ImportError:
    _sensing_native = None  # type: ignore[assignment]

HAS_NATIVE_ACCEL: bool = _sensing_native is not None

GRID_WIDTH: int = 64
GRID_HEIGHT: int = 36
GRID_SIZE: int = GRID_WIDTH * GRID_HEIGHT


def backend_name() -> str:
    """Return ``'rust'`` if the PyO3 extension is loaded, else ``'python'``."""
    return "rust" if HAS_NATIVE_ACCEL else "python"


@dataclass(frozen=True)
class RegionMask:
    """Normalized exclusion rectangle in ``[0.0, 1.0]`` frame coordinates."""

    x: float
    y: float
    width: float
    height: float

    @classmethod
    def from_pixels(
        cls,
        x: float,
        y: float,
        width: float,
        height: float,
        frame_width: int,
        frame_height: int,
    ) -> RegionMask:
        if frame_width <= 0 or frame_height <= 0:
            raise ValueError("frame_width and frame_height must be positive")
        return cls(
            x=max(0.0, min(1.0, x / frame_width)),
            y=max(0.0, min(1.0, y / frame_height)),
            width=max(0.0, min(1.0, width / frame_width)),
            height=max(0.0, min(1.0, height / frame_height)),
        )

    def contains(self, nx: float, ny: float) -> bool:
        if self.width <= 0.0 or self.height <= 0.0:
            return False
        return (
            self.x <= nx <= self.x + self.width
            and self.y <= ny <= self.y + self.height
        )

    def to_tuple(self) -> tuple[float, float, float, float]:
        return (
            float(self.x),
            float(self.y),
            float(self.width),
            float(self.height),
        )


@dataclass(frozen=True)
class FrameDiffResult:
    """Result of comparing two 64x36 grayscale grids."""

    change_ratio: float
    changed_rect: tuple[float, float, float, float] | None
    changed_cells: int
    total_active_cells: int

    def exceeds(self, min_change_ratio: float) -> bool:
        return self.change_ratio >= min_change_ratio


def _normalize_masks(
    masks: Iterable[RegionMask | tuple[float, float, float, float]] | None,
) -> list[RegionMask]:
    if not masks:
        return []
    result: list[RegionMask] = []
    for item in masks:
        if isinstance(item, RegionMask):
            result.append(item)
        else:
            x, y, w, h = item
            result.append(RegionMask(float(x), float(y), float(w), float(h)))
    return result


def _parse_pixel_format(pixel_format: str) -> bool:
    fmt = pixel_format.lower()
    if fmt == "rgb":
        return False
    if fmt == "bgra":
        return True
    raise ValueError(
        f"Unsupported pixel_format {pixel_format!r}; expected 'rgb' or 'bgra'"
    )


def extract_frame_bytes(frame: Any) -> tuple[bytes | bytearray | memoryview, int, int, str]:
    """Extract raw pixel bytes, dimensions, and format from an MSS/frame object.

    Prefers raw ``bgra`` when present and properly sized so callers avoid an
    unnecessary Python-side BGRA->RGB conversion on the hot path.
    """
    width = int(frame.width)
    height = int(frame.height)
    bgra = getattr(frame, "bgra", None)
    if (
        isinstance(bgra, (bytes, bytearray, memoryview))
        and len(bgra) == width * height * 4
    ):
        return bgra, width, height, "bgra"
    rgb = getattr(frame, "rgb", None)
    if (
        isinstance(rgb, (bytes, bytearray, memoryview))
        and len(rgb) == width * height * 3
    ):
        return rgb, width, height, "rgb"
    raise ValueError(
        f"Frame object does not expose valid bgra or rgb bytes for {width}x{height}"
    )


# ---------------------------------------------------------------------------
# Pure-Python / NumPy / Pillow fallback implementations
# ---------------------------------------------------------------------------


def _py_compute_grayscale_grid(
    data: bytes | bytearray | memoryview,
    width: int,
    height: int,
    pixel_format: str = "rgb",
) -> bytes:
    if width <= 0 or height <= 0:
        raise ValueError("Frame dimensions must be positive")
    is_bgra = _parse_pixel_format(pixel_format)
    channels = 4 if is_bgra else 3
    expected = width * height * channels
    if len(data) != expected:
        raise ValueError(
            f"Expected {expected} bytes for {width}x{height} ({channels} ch), got {len(data)}"
        )

    arr = np.frombuffer(data, dtype=np.uint8).reshape((height, width, channels))
    if is_bgra:
        r = arr[:, :, 2].astype(np.uint32)
        g = arr[:, :, 1].astype(np.uint32)
        b = arr[:, :, 0].astype(np.uint32)
    else:
        r = arr[:, :, 0].astype(np.uint32)
        g = arr[:, :, 1].astype(np.uint32)
        b = arr[:, :, 2].astype(np.uint32)

    luma = (77 * r + 150 * g + 29 * b) >> 8

    grid = np.empty((GRID_HEIGHT, GRID_WIDTH), dtype=np.uint8)
    for cy in range(GRID_HEIGHT):
        y0 = (cy * height) // GRID_HEIGHT
        y1 = min(height, max(y0 + 1, ((cy + 1) * height) // GRID_HEIGHT))
        row_slice = luma[y0:y1]
        for cx in range(GRID_WIDTH):
            x0 = (cx * width) // GRID_WIDTH
            x1 = min(width, max(x0 + 1, ((cx + 1) * width) // GRID_WIDTH))
            cell = row_slice[:, x0:x1]
            grid[cy, cx] = int(cell.sum()) // cell.size
    return grid.tobytes()


def _py_diff_grayscale_grids(
    prev_grid: bytes | bytearray | memoryview,
    curr_grid: bytes | bytearray | memoryview,
    masks: Sequence[RegionMask | tuple[float, float, float, float]] | None = None,
    cell_threshold: int = 12,
) -> FrameDiffResult:
    if len(prev_grid) != GRID_SIZE or len(curr_grid) != GRID_SIZE:
        raise ValueError(
            f"Expected grayscale grids of length {GRID_SIZE}, "
            f"got {len(prev_grid)} and {len(curr_grid)}"
        )

    parsed_masks = _normalize_masks(masks)
    prev_arr = np.frombuffer(prev_grid, dtype=np.uint8).reshape(
        (GRID_HEIGHT, GRID_WIDTH)
    )
    curr_arr = np.frombuffer(curr_grid, dtype=np.uint8).reshape(
        (GRID_HEIGHT, GRID_WIDTH)
    )
    diff = np.abs(prev_arr.astype(np.int16) - curr_arr.astype(np.int16))

    active_mask = np.ones((GRID_HEIGHT, GRID_WIDTH), dtype=bool)
    if parsed_masks:
        xs = (np.arange(GRID_WIDTH, dtype=np.float32) + 0.5) / GRID_WIDTH
        ys = (np.arange(GRID_HEIGHT, dtype=np.float32) + 0.5) / GRID_HEIGHT
        gx, gy = np.meshgrid(xs, ys)
        for m in parsed_masks:
            if m.width <= 0.0 or m.height <= 0.0:
                continue
            inside = (
                (gx >= m.x)
                & (gx <= m.x + m.width)
                & (gy >= m.y)
                & (gy <= m.y + m.height)
            )
            active_mask &= ~inside

    total_active = int(active_mask.sum())
    changed_mask = active_mask & (diff >= cell_threshold)
    changed_cells = int(changed_mask.sum())

    if total_active == 0:
        change_ratio = 0.0
    else:
        change_ratio = float(changed_cells / total_active)

    if changed_cells == 0:
        changed_rect = None
    else:
        ys_idx, xs_idx = np.nonzero(changed_mask)
        min_cx, max_cx = int(xs_idx.min()), int(xs_idx.max())
        min_cy, max_cy = int(ys_idx.min()), int(ys_idx.max())
        changed_rect = (
            min_cx / GRID_WIDTH,
            min_cy / GRID_HEIGHT,
            (max_cx - min_cx + 1) / GRID_WIDTH,
            (max_cy - min_cy + 1) / GRID_HEIGHT,
        )

    return FrameDiffResult(
        change_ratio=change_ratio,
        changed_rect=changed_rect,
        changed_cells=changed_cells,
        total_active_cells=total_active,
    )


def _py_encode_jpeg(
    data: bytes | bytearray | memoryview,
    width: int,
    height: int,
    pixel_format: str = "rgb",
    quality: int = 70,
) -> bytes:
    if width <= 0 or height <= 0:
        raise ValueError("Image dimensions must be positive")
    is_bgra = _parse_pixel_format(pixel_format)
    channels = 4 if is_bgra else 3
    expected = width * height * channels
    if len(data) != expected:
        raise ValueError(
            f"Expected {expected} bytes for {width}x{height} ({channels} ch), got {len(data)}"
        )
    q = max(1, min(100, int(quality)))
    raw = bytes(data) if not isinstance(data, bytes) else data
    if is_bgra:
        image = Image.frombytes("RGB", (width, height), raw, "raw", "BGRX")
    else:
        image = Image.frombytes("RGB", (width, height), raw)
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=q, optimize=True)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Public API (auto-dispatches to Rust PyO3 extension when available)
# ---------------------------------------------------------------------------


def compute_grayscale_grid(
    data: bytes | bytearray | memoryview,
    width: int,
    height: int,
    *,
    pixel_format: str = "rgb",
    use_native: bool = True,
) -> bytes:
    """Compute a 64x36 grayscale grid from raw RGB or BGRA pixel bytes."""
    if use_native and _sensing_native is not None:
        raw = bytes(data) if not isinstance(data, bytes) else data
        return _sensing_native.compute_grayscale_grid(raw, width, height, pixel_format)
    return _py_compute_grayscale_grid(data, width, height, pixel_format)


def diff_grayscale_grids(
    prev_grid: bytes | bytearray | memoryview,
    curr_grid: bytes | bytearray | memoryview,
    *,
    masks: Sequence[RegionMask | tuple[float, float, float, float]] | None = None,
    cell_threshold: int = 12,
    use_native: bool = True,
) -> FrameDiffResult:
    """Compare two 64x36 grayscale grids, skipping any masked regions."""
    if use_native and _sensing_native is not None:
        mask_tuples = [m.to_tuple() for m in _normalize_masks(masks)]
        p = bytes(prev_grid) if not isinstance(prev_grid, bytes) else prev_grid
        c = bytes(curr_grid) if not isinstance(curr_grid, bytes) else curr_grid
        ratio, rect, changed, active = _sensing_native.diff_grayscale_grids(
            p, c, mask_tuples, int(cell_threshold)
        )
        return FrameDiffResult(
            change_ratio=float(ratio),
            changed_rect=tuple(float(v) for v in rect) if rect is not None else None,
            changed_cells=int(changed),
            total_active_cells=int(active),
        )
    return _py_diff_grayscale_grids(
        prev_grid, curr_grid, masks=masks, cell_threshold=cell_threshold
    )


def diff_frames(
    prev_data: bytes | bytearray | memoryview,
    curr_data: bytes | bytearray | memoryview,
    width: int,
    height: int,
    *,
    pixel_format: str = "rgb",
    masks: Sequence[RegionMask | tuple[float, float, float, float]] | None = None,
    cell_threshold: int = 12,
    use_native: bool = True,
) -> FrameDiffResult:
    """Diff two raw RGB/BGRA frames on a 64x36 grayscale grid with region masking."""
    if use_native and _sensing_native is not None:
        mask_tuples = [m.to_tuple() for m in _normalize_masks(masks)]
        p = bytes(prev_data) if not isinstance(prev_data, bytes) else prev_data
        c = bytes(curr_data) if not isinstance(curr_data, bytes) else curr_data
        ratio, rect, changed, active = _sensing_native.diff_frames(
            p, c, width, height, pixel_format, mask_tuples, int(cell_threshold)
        )
        return FrameDiffResult(
            change_ratio=float(ratio),
            changed_rect=tuple(float(v) for v in rect) if rect is not None else None,
            changed_cells=int(changed),
            total_active_cells=int(active),
        )
    prev_grid = _py_compute_grayscale_grid(prev_data, width, height, pixel_format)
    curr_grid = _py_compute_grayscale_grid(curr_data, width, height, pixel_format)
    return _py_diff_grayscale_grids(
        prev_grid, curr_grid, masks=masks, cell_threshold=cell_threshold
    )


def encode_jpeg(
    data: bytes | bytearray | memoryview,
    width: int,
    height: int,
    *,
    pixel_format: str = "rgb",
    quality: int = 70,
    use_native: bool = True,
) -> bytes:
    """Encode raw RGB or BGRA pixel bytes into JPEG bytes."""
    if use_native and _sensing_native is not None:
        raw = bytes(data) if not isinstance(data, bytes) else data
        return _sensing_native.encode_jpeg(
            raw, int(width), int(height), pixel_format, int(quality)
        )
    return _py_encode_jpeg(data, width, height, pixel_format, quality)


def save_jpeg(
    path: str,
    data: bytes | bytearray | memoryview,
    width: int,
    height: int,
    *,
    pixel_format: str = "rgb",
    quality: int = 70,
    use_native: bool = True,
) -> str:
    """Encode raw RGB/BGRA bytes as JPEG and write them to ``path``."""
    jpeg_bytes = encode_jpeg(
        data,
        width,
        height,
        pixel_format=pixel_format,
        quality=quality,
        use_native=use_native,
    )
    with open(path, "wb") as f:
        f.write(jpeg_bytes)
    return path


class FrameDiffer:
    """Per-monitor stateful 64x36 grayscale frame differ with region masking.

    Thread-safe so it can be called from a background worker thread via
    ``asyncio.to_thread`` or ``ThreadPoolExecutor``.
    """

    def __init__(
        self,
        *,
        masks: Sequence[RegionMask | tuple[float, float, float, float]] | None = None,
        cell_threshold: int = 12,
        min_change_ratio: float = 0.01,
        use_native: bool = True,
    ) -> None:
        self._lock = threading.RLock()
        self._masks: list[RegionMask] = _normalize_masks(masks)
        self.cell_threshold = int(cell_threshold)
        self.min_change_ratio = float(min_change_ratio)
        self.use_native = use_native
        self._prev_grids: dict[Any, bytes] = {}

    @property
    def masks(self) -> tuple[RegionMask, ...]:
        with self._lock:
            return tuple(self._masks)

    def set_masks(
        self,
        masks: Sequence[RegionMask | tuple[float, float, float, float]] | None,
    ) -> None:
        with self._lock:
            self._masks = _normalize_masks(masks)

    def reset(self, monitor_id: Any | None = None) -> None:
        """Clear cached baseline grid(s) (e.g. on pause, resume, or topology change)."""
        with self._lock:
            if monitor_id is None:
                self._prev_grids.clear()
            else:
                self._prev_grids.pop(monitor_id, None)

    def check_frame(
        self,
        monitor_id: Any,
        frame: Any,
    ) -> FrameDiffResult:
        """Compute diff against the previous frame for ``monitor_id``.

        The very first frame for a monitor establishes the baseline and reports
        ``change_ratio=1.0`` (full change) so initial frames are not suppressed.
        """
        data, width, height, pixel_format = extract_frame_bytes(frame)
        return self.check_bytes(
            monitor_id,
            data,
            width,
            height,
            pixel_format=pixel_format,
        )

    def check_bytes(
        self,
        monitor_id: Any,
        data: bytes | bytearray | memoryview,
        width: int,
        height: int,
        *,
        pixel_format: str = "rgb",
    ) -> FrameDiffResult:
        curr_grid = compute_grayscale_grid(
            data,
            width,
            height,
            pixel_format=pixel_format,
            use_native=self.use_native,
        )
        with self._lock:
            prev_grid = self._prev_grids.get(monitor_id)
            self._prev_grids[monitor_id] = curr_grid
            masks = list(self._masks)

        if prev_grid is None:
            # Compute active cell count under current masks for baseline reporting
            baseline = diff_grayscale_grids(
                curr_grid,
                curr_grid,
                masks=masks,
                cell_threshold=self.cell_threshold,
                use_native=self.use_native,
            )
            return FrameDiffResult(
                change_ratio=1.0 if baseline.total_active_cells > 0 else 0.0,
                changed_rect=(0.0, 0.0, 1.0, 1.0)
                if baseline.total_active_cells > 0
                else None,
                changed_cells=baseline.total_active_cells,
                total_active_cells=baseline.total_active_cells,
            )

        return diff_grayscale_grids(
            prev_grid,
            curr_grid,
            masks=masks,
            cell_threshold=self.cell_threshold,
            use_native=self.use_native,
        )
