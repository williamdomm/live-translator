"""What the machine has (memory, graphics memory, chip), read once, so a profile can be sized to it.

Every probe is best-effort and fast: a value that cannot be read stays None, and the profile then keeps its
conservative default rather than guessing high.
"""

from __future__ import annotations

import logging
import os
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass
from functools import cache

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Hardware:
    os: str  # "mac" | "windows" | "linux"
    ram_gb: float | None = None
    gpu: str | None = None  # chip or graphics card name
    vram_gb: float | None = None  # dedicated graphics memory; None on Apple silicon (shared memory)
    cores: int | None = None

    def describe(self) -> str:
        parts = [self.gpu or platform.machine()]
        if self.ram_gb:
            parts.append(f"{self.ram_gb:.0f} GB RAM")
        if self.vram_gb:
            parts.append(f"{self.vram_gb:.1f} GB graphics memory")
        return ", ".join(parts)


def _run(*cmd: str) -> str | None:
    if shutil.which(cmd[0]) is None:
        return None
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # no console window flashing on Windows
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=5, check=True, creationflags=flags)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def _ram_gb() -> float | None:
    """Total memory without a dependency: sysctl on macOS, GlobalMemoryStatusEx on Windows, sysconf else."""
    try:
        if sys.platform == "darwin":
            out = _run("sysctl", "-n", "hw.memsize")
            return int(out) / 2**30 if out else None
        if sys.platform == "win32":
            import ctypes

            class _Status(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = _Status()
            status.dwLength = ctypes.sizeof(_Status)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined,unused-ignore]
                return None
            return status.ullTotalPhys / 2**30
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    except (OSError, ValueError, AttributeError):
        return None


def _nvidia() -> tuple[str, float] | None:
    out = _run("nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits")
    if not out:
        return None
    best: tuple[str, float] | None = None
    for line in out.splitlines():
        name, _, mib = line.rpartition(",")
        try:
            card = (name.strip(), float(mib) / 1024)
        except ValueError:
            continue
        if best is None or card[1] > best[1]:
            best = card
    return best


def _windows_gpu() -> tuple[str, float | None] | None:
    """Any graphics card (AMD, Intel, NVIDIA without nvidia-smi). AdapterRAM is a 32-bit field, so cards
    with 4 GB or more read as about 4 GB: enough to tell a small card from a large one."""
    out = _run(
        "powershell",
        "-NoProfile",
        "-Command",
        "Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name + '|' + $_.AdapterRAM }",
    )
    if not out:
        return None
    best: tuple[str, float | None] | None = None
    for line in out.splitlines():
        name, _, ram = line.partition("|")
        try:
            gb: float | None = int(ram) / 2**30 if ram.strip() else None
        except ValueError:
            gb = None
        if best is None or (gb or 0) > (best[1] or 0):
            best = (name.strip(), gb)
    return best


@cache
def detect() -> Hardware:
    cores = os.cpu_count()
    if sys.platform == "darwin":
        chip = _run("sysctl", "-n", "machdep.cpu.brand_string")
        return Hardware("mac", _ram_gb(), chip, None, cores)
    if sys.platform == "win32":
        card: tuple[str, float | None] | None = _nvidia() or _windows_gpu()
        name, vram = card if card else (None, None)
        return Hardware("windows", _ram_gb(), name, vram, cores)
    card = _nvidia()
    return Hardware("linux", _ram_gb(), card[0] if card else None, card[1] if card else None, cores)
