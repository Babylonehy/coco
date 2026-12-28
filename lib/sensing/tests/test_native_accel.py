"""Tests for Rust/Python native_accel 64x36 frame diffing and JPEG encoding."""

from __future__ import annotations

import io
from types import SimpleNamespace

import pytest
from PIL import Image
from sensing.native_accel import (
    GRID_HEIGHT,
    GRID_SIZE,
    GRID_WIDTH,
    HAS_NATIVE_ACCEL,
    FrameDiffer,
    RegionMask,
    backend_name,
    compute_grayscale_grid,
    diff_frames,
    diff_grayscale_grids,
    encode_jpeg,
    extract_frame_bytes,
    save_jpeg,
)


def _solid_rgb(width: int, height: int, r: int, g: int, b: int) -> bytes:
    return bytes([r, g, b]) * (width * height)


def _solid_bgra(width: int, height: int, r: int, g: int, b: int) -> bytes:
    return bytes([b, g, r, 255]) * (width * height)


def test_backend_name_matches_availability():
    assert backend_name() == ("rust" if HAS_NATIVE_ACCEL else "python")


def test_identical_frames_report_zero_change():
    frame = _solid_rgb(128, 72, 40, 80, 120)
    result = diff_frames(frame, frame, 128, 72, pixel_format="rgb", use_native=False)
    assert result.change_ratio == 0.0
    assert result.changed_rect is None
    assert result.changed_cells == 0
    assert result.total_active_cells == GRID_SIZE


def test_bgra_and_rgb_produce_identical_grayscale_grids():
    rgb = _solid_rgb(128, 72, 200, 100, 50)
    bgra = _solid_bgra(128, 72, 200, 100, 50)

    g_rgb = compute_grayscale_grid(rgb, 128, 72, pixel_format="rgb", use_native=False)
    g_bgra = compute_grayscale_grid(
        bgra, 128, 72, pixel_format="bgra", use_native=False
    )

    assert len(g_rgb) == GRID_SIZE
    assert g_rgb == g_bgra


def test_region_mask_ignores_status_bar_and_own_ui_changes():
    width, height = 128, 72
    prev = bytearray(_solid_rgb(width, height, 20, 20, 20))
    curr = bytearray(prev)

    # Mutate only the top 2 rows (status bar: y in [0, 1/36))
    for y in range(2):
        for x in range(width):
            idx = (y * width + x) * 3
            curr[idx : idx + 3] = bytes([250, 250, 250])

    unmasked = diff_frames(
        prev, curr, width, height, pixel_format="rgb", cell_threshold=12
    )
    assert unmasked.changed_cells == GRID_WIDTH
    assert unmasked.change_ratio == pytest.approx(GRID_WIDTH / GRID_SIZE)
    assert unmasked.changed_rect is not None
    assert unmasked.changed_rect[0] == pytest.approx(0.0)
    assert unmasked.changed_rect[1] == pytest.approx(0.0)
    assert unmasked.changed_rect[2] == pytest.approx(1.0)

    status_bar_mask = RegionMask.from_pixels(0, 0, width, 4, width, height)
    masked = diff_frames(
        prev,
        curr,
        width,
        height,
        pixel_format="rgb",
        masks=[status_bar_mask],
        cell_threshold=12,
    )
    assert masked.changed_cells == 0
    assert masked.change_ratio == 0.0
    assert masked.changed_rect is None
    assert masked.total_active_cells < GRID_SIZE


def test_changed_rect_bounds_localized_region():
    width, height = GRID_WIDTH, GRID_HEIGHT
    prev = bytearray(_solid_rgb(width, height, 0, 0, 0))
    curr = bytearray(prev)
    for y in range(9, 18):
        for x in range(16, 32):
            idx = (y * width + x) * 3
            curr[idx : idx + 3] = bytes([220, 220, 220])

    result = diff_frames(prev, curr, width, height, pixel_format="rgb")
    assert result.changed_cells == 16 * 9
    assert result.change_ratio == pytest.approx((16 * 9) / GRID_SIZE)
    assert result.changed_rect == pytest.approx((0.25, 0.25, 0.25, 0.25))


def test_encode_and_save_jpeg_rgb_and_bgra(tmp_path):
    width, height = 64, 36
    rgb = _solid_rgb(width, height, 210, 80, 40)
    bgra = _solid_bgra(width, height, 210, 80, 40)

    jpg_rgb = encode_jpeg(rgb, width, height, pixel_format="rgb", quality=85)
    jpg_bgra = encode_jpeg(bgra, width, height, pixel_format="bgra", quality=85)

    for payload in (jpg_rgb, jpg_bgra):
        assert payload[:2] == b"\xff\xd8"
        with Image.open(io.BytesIO(payload)) as img:
            assert img.format == "JPEG"
            assert img.size == (width, height)
            r, g, b = img.getpixel((width // 2, height // 2))
            assert abs(r - 210) < 10
            assert abs(g - 80) < 10
            assert abs(b - 40) < 10

    out_path = tmp_path / "frame.jpg"
    saved = save_jpeg(str(out_path), bgra, width, height, pixel_format="bgra")
    assert saved == str(out_path)
    assert out_path.exists()
    with Image.open(out_path) as img:
        assert img.format == "JPEG"
        assert img.size == (width, height)


def test_encode_jpeg_rejects_invalid_inputs():
    with pytest.raises(ValueError, match="Expected"):
        encode_jpeg(b"\x00" * 10, 10, 10, pixel_format="rgb")
    with pytest.raises(ValueError, match="Unsupported pixel_format"):
        encode_jpeg(b"\x00" * 300, 10, 10, pixel_format="rgba")


def test_frame_differ_baseline_gating_and_reset():
    differ = FrameDiffer(min_change_ratio=0.05)
    f1 = SimpleNamespace(width=64, height=36, rgb=_solid_rgb(64, 36, 10, 10, 10))
    f2 = SimpleNamespace(width=64, height=36, rgb=_solid_rgb(64, 36, 10, 10, 10))
    f3 = SimpleNamespace(width=64, height=36, rgb=_solid_rgb(64, 36, 200, 200, 200))

    # First frame establishes baseline (always reports full change)
    r1 = differ.check_frame(1, f1)
    assert r1.change_ratio == 1.0
    assert r1.exceeds(0.05)

    # Identical second frame is below threshold
    r2 = differ.check_frame(1, f2)
    assert r2.change_ratio == 0.0
    assert not r2.exceeds(0.05)

    # Full-screen change exceeds threshold
    r3 = differ.check_frame(1, f3)
    assert r3.change_ratio == 1.0
    assert r3.exceeds(0.05)

    # Reset clears baseline so next frame is treated as fresh baseline
    differ.reset()
    r4 = differ.check_frame(1, f3)
    assert r4.change_ratio == 1.0


def test_extract_frame_bytes_prefers_bgra_and_falls_back_to_rgb():
    bgra_frame = SimpleNamespace(
        width=4, height=2, bgra=bytes(4 * 2 * 4), rgb=bytes(4 * 2 * 3)
    )
    data, w, h, fmt = extract_frame_bytes(bgra_frame)
    assert (w, h, fmt) == (4, 2, "bgra")
    assert len(data) == 32

    rgb_only = SimpleNamespace(width=4, height=2, rgb=bytes(4 * 2 * 3))
    data, w, h, fmt = extract_frame_bytes(rgb_only)
    assert (w, h, fmt) == (4, 2, "rgb")
    assert len(data) == 24


@pytest.mark.skipif(not HAS_NATIVE_ACCEL, reason="Rust native extension not built")
def test_native_and_python_fallback_produce_identical_diff_results():
    width, height = 128, 72
    prev = bytearray(_solid_rgb(width, height, 30, 60, 90))
    curr = bytearray(prev)
    for y in range(10, 30):
        for x in range(20, 60):
            idx = (y * width + x) * 3
            curr[idx : idx + 3] = bytes([240, 20, 180])

    masks = [RegionMask(0.0, 0.0, 1.0, 0.05)]
    py_grid_prev = compute_grayscale_grid(prev, width, height, use_native=False)
    rs_grid_prev = compute_grayscale_grid(prev, width, height, use_native=True)
    assert py_grid_prev == rs_grid_prev

    py_res = diff_grayscale_grids(
        py_grid_prev,
        compute_grayscale_grid(curr, width, height, use_native=False),
        masks=masks,
        use_native=False,
    )
    rs_res = diff_frames(prev, curr, width, height, masks=masks, use_native=True)
    assert rs_res.changed_cells == py_res.changed_cells
    assert rs_res.total_active_cells == py_res.total_active_cells
    assert rs_res.change_ratio == pytest.approx(py_res.change_ratio)
    assert rs_res.changed_rect == pytest.approx(py_res.changed_rect)
