"""Tests for sensing.native_smoke packaged/CI verification."""

from __future__ import annotations

import pytest
from sensing import native_accel, native_smoke


def test_native_smoke_fails_when_falling_back_to_python(monkeypatch):
    monkeypatch.setattr(native_accel, "HAS_NATIVE_ACCEL", False)
    with pytest.raises(RuntimeError, match="Expected Rust native accelerator"):
        native_smoke.main()


@pytest.mark.skipif(
    not native_accel.HAS_NATIVE_ACCEL,
    reason="_sensing_native Rust extension is not built in this environment",
)
def test_native_smoke_passes_with_rust_backend(capsys):
    native_smoke.main()
    captured = capsys.readouterr()
    assert "backend=rust" in captured.out
