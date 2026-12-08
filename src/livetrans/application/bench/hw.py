"""Describe the machine a benchmark ran on, and measure process memory."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess


def _run(cmd: list[str]) -> str | None:
    try:
        return (
            subprocess.run(cmd, capture_output=True, text=True, timeout=5, check=False).stdout.strip() or None
        )
    except (OSError, subprocess.SubprocessError):
        return None


def describe() -> dict[str, object]:
    info: dict[str, object] = {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
        "python": platform.python_version(),
    }
    if platform.system() == "Darwin":
        info["chip"] = _run(["sysctl", "-n", "machdep.cpu.brand_string"])
        mem = _run(["sysctl", "-n", "hw.memsize"])
        info["ram_gb"] = round(int(mem) / 2**30) if mem else None
    else:
        info["chip"] = platform.processor() or None
        try:
            import psutil

            info["ram_gb"] = round(psutil.virtual_memory().total / 2**30)
        except ImportError:
            info["ram_gb"] = None
    if shutil.which("nvidia-smi"):
        info["gpu"] = _run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"])
    return info


def rss_mb(pid: int | None = None) -> float | None:
    """Resident memory of a process. On Apple Silicon, Metal buffers of llama-server
    may not be fully counted here, so treat it as a lower bound."""
    try:
        import psutil

        return psutil.Process(pid or os.getpid()).memory_info().rss / 2**20
    except Exception:  # psutil missing or process gone
        return None
