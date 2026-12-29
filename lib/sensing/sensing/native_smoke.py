"""Verify that the Rust PyO3 ``_sensing_native`` accelerator is bundled and works."""

from __future__ import annotations

import importlib
import io

from PIL import Image
from sensing import native_accel


def main() -> None:
    if not native_accel.HAS_NATIVE_ACCEL or native_accel.backend_name() != "rust":
        raise RuntimeError(
            "Expected Rust native accelerator (_sensing_native), "
            f"but sensing.native_accel fell back to backend={native_accel.backend_name()!r}."
        )

    native_mod = importlib.import_module("_sensing_native")

    width, height = 64, 36
    frame_a = bytes([20, 40, 60]) * (width * height)
    frame_b = bytes([200, 180, 160]) * (width * height)
    bgra = bytes([60, 40, 20, 255]) * (width * height)

    grid_rgb = native_accel.compute_grayscale_grid(
        frame_a, width, height, pixel_format="rgb", use_native=True
    )
    grid_bgra = native_accel.compute_grayscale_grid(
        bgra, width, height, pixel_format="bgra", use_native=True
    )
    if len(grid_rgb) != native_accel.GRID_SIZE or grid_rgb != grid_bgra:
        raise RuntimeError(
            "Native compute_grayscale_grid produced inconsistent RGB/BGRA output."
        )

    diff = native_accel.diff_frames(
        frame_a, frame_b, width, height, pixel_format="rgb", use_native=True
    )
    if diff.changed_cells != native_accel.GRID_SIZE or diff.change_ratio != 1.0:
        raise RuntimeError(
            f"Native diff_frames returned unexpected result: {diff!r}"
        )

    jpeg_bytes = native_accel.encode_jpeg(
        bgra, width, height, pixel_format="bgra", quality=80, use_native=True
    )
    if not jpeg_bytes.startswith(b"\xff\xd8"):
        raise RuntimeError("Native encode_jpeg did not produce valid JPEG header.")
    with Image.open(io.BytesIO(jpeg_bytes)) as img:
        if img.size != (width, height):
            raise RuntimeError(
                f"Native encode_jpeg decoded to unexpected size {img.size}."
            )

    module_path = getattr(native_mod, "__file__", "<built-in>")
    print(
        f"Sensing native smoke passed: backend={native_accel.backend_name()}, "
        f"module={module_path}"
    )


if __name__ == "__main__":
    main()
