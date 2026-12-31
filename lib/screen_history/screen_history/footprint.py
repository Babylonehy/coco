"""Read the macOS physical footprint of a child without launching a sampler."""

from __future__ import annotations

import ctypes
import sys


class _RUsageInfoV0(ctypes.Structure):
    # Fixed ABI from <sys/resource.h>. Later versions require larger buffers.
    _fields_ = [
        ("uuid", ctypes.c_uint8 * 16),
        ("user_time", ctypes.c_uint64),
        ("system_time", ctypes.c_uint64),
        ("pkg_idle_wkups", ctypes.c_uint64),
        ("interrupt_wkups", ctypes.c_uint64),
        ("pageins", ctypes.c_uint64),
        ("wired_size", ctypes.c_uint64),
        ("resident_size", ctypes.c_uint64),
        ("phys_footprint", ctypes.c_uint64),
        ("proc_start_abstime", ctypes.c_uint64),
        ("proc_exit_abstime", ctypes.c_uint64),
    ]


if sys.platform == "darwin":
    _usage = ctypes.CDLL("/usr/lib/libproc.dylib").proc_pid_rusage
    _usage.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.POINTER(_RUsageInfoV0)]
    _usage.restype = ctypes.c_int


def footprint_bytes(pid: int) -> int | None:
    """Return None on other platforms or if the child exited between checks."""
    if sys.platform != "darwin":
        return None
    info = _RUsageInfoV0()
    if _usage(pid, 0, ctypes.byref(info)) != 0:
        return None
    return info.phys_footprint
