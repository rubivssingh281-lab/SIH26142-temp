"""Cross-platform live host PC telemetry (CPU, RAM, Fixed Drives Storage, Device)."""

from __future__ import annotations

import collections
import os
import platform
import shutil
import threading
import time
from typing import Any, Deque, Dict, List, Optional, Tuple

_LOCK = threading.Lock()
_LAST_CPU_TIMES: Optional[Tuple[int, int, int]] = None
_LAST_CPU_PCT: int = 12
_CPU_TREND: Deque[int] = collections.deque(maxlen=12)
_RAM_TREND: Deque[int] = collections.deque(maxlen=12)
_STORAGE_TREND: Deque[int] = collections.deque(maxlen=12)


def _win_system_times() -> Optional[Tuple[int, int, int]]:
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        idle = wintypes.FILETIME()
        kernel = wintypes.FILETIME()
        user = wintypes.FILETIME()
        if not ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
        ):
            return None
        to_int = lambda ft: (ft.dwHighDateTime << 32) | ft.dwLowDateTime
        return to_int(idle), to_int(kernel), to_int(user)
    except Exception:
        return None


def sample_cpu_pct() -> int:
    """Return live host CPU utilization percentage (0-100)."""
    global _LAST_CPU_TIMES, _LAST_CPU_PCT
    with _LOCK:
        if os.name == "nt":
            prev = _LAST_CPU_TIMES
            if prev is None:
                prev = _win_system_times()
                if prev is not None:
                    time.sleep(0.05)
            curr = _win_system_times()
            if prev is not None and curr is not None:
                d_idle = max(0, curr[0] - prev[0])
                d_kernel = max(0, curr[1] - prev[1])
                d_user = max(0, curr[2] - prev[2])
                total = d_kernel + d_user
                _LAST_CPU_TIMES = curr
                if total > 0:
                    busy = max(0, total - d_idle)
                    pct = round((busy / total) * 100)
                    _LAST_CPU_PCT = max(1, min(100, pct))
                    return _LAST_CPU_PCT
            return _LAST_CPU_PCT

        try:
            load1 = os.getloadavg()[0]
            cores = os.cpu_count() or 1
            pct = max(1, min(100, round((load1 / cores) * 100)))
            _LAST_CPU_PCT = pct
            return pct
        except Exception:
            return _LAST_CPU_PCT


def host_memory_gb() -> Tuple[float, float, int]:
    """Return (used_gb, total_gb, used_pct) of physical host RAM."""
    try:
        if os.name == "nt":
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            mem = MEMORYSTATUSEX()
            mem.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem))
            total_gb = mem.ullTotalPhys / (1024 ** 3)
            used_gb = (mem.ullTotalPhys - mem.ullAvailPhys) / (1024 ** 3)
            pct = int(mem.dwMemoryLoad) or round((used_gb / max(0.1, total_gb)) * 100)
            return round(used_gb, 2), round(total_gb, 2), max(1, min(100, pct))

        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            info: Dict[str, int] = {}
            for line in f:
                parts = line.split(":")
                if len(parts) == 2:
                    info[parts[0].strip()] = int(parts[1].strip().split()[0])
            total_kb = info.get("MemTotal", 8 * 1024 * 1024)
            avail_kb = info.get("MemAvailable", info.get("MemFree", 4 * 1024 * 1024))
            used_gb = (total_kb - avail_kb) / (1024 ** 2)
            total_gb = total_kb / (1024 ** 2)
            pct = round((used_gb / max(0.1, total_gb)) * 100)
            return round(used_gb, 2), round(total_gb, 2), max(1, min(100, pct))
    except Exception:
        return 4.0, 16.0, 25


def _windows_fixed_drives() -> List[str]:
    if os.name != "nt":
        return ["/"]
    try:
        import ctypes

        buf = ctypes.create_unicode_buffer(256)
        length = ctypes.windll.kernel32.GetLogicalDriveStringsW(255, buf)
        raw = buf[:length].split("\x00")
        fixed: List[str] = []
        DRIVE_FIXED = 3
        for drv in raw:
            if drv and ctypes.windll.kernel32.GetDriveTypeW(drv) == DRIVE_FIXED:
                fixed.append(drv)
        return fixed or [os.path.splitdrive(os.getcwd())[0] + "\\"]
    except Exception:
        return [os.path.splitdrive(os.getcwd())[0] + "\\"]


def host_storage_stats(workspace_path: str = ".") -> Dict[str, Any]:
    """Measure live physical PC disk storage across fixed drives and the workspace drive."""
    drives: List[Dict[str, Any]] = []
    total_bytes = 0
    used_bytes = 0
    for drv in _windows_fixed_drives():
        try:
            u = shutil.disk_usage(drv)
            total_bytes += u.total
            used_bytes += u.used
            drives.append({
                "drive": drv.rstrip("\\/"),
                "used_gb": round(u.used / (1024 ** 3), 2),
                "total_gb": round(u.total / (1024 ** 3), 2),
                "pct": round((u.used / max(1, u.total)) * 100),
            })
        except OSError:
            continue

    if total_bytes == 0:
        u = shutil.disk_usage(workspace_path)
        total_bytes = u.total
        used_bytes = u.used
        drives.append({
            "drive": os.path.splitdrive(os.path.abspath(workspace_path))[0] or "/",
            "used_gb": round(u.used / (1024 ** 3), 2),
            "total_gb": round(u.total / (1024 ** 3), 2),
            "pct": round((u.used / max(1, u.total)) * 100),
        })

    used_gb = round(used_bytes / (1024 ** 3), 2)
    total_gb = round(total_bytes / (1024 ** 3), 2)
    # Use decimal GB/TB ratio (1000^4) matching OS Explorer or binary GiB consistently in TB readout:
    used_tb = round(used_bytes / (1024 ** 4), 2)
    total_tb = round(total_bytes / (1024 ** 4), 2)
    used_pct = round((used_bytes / max(1, total_bytes)) * 100)

    return {
        "used_gb": used_gb,
        "total_gb": total_gb,
        "used_tb": used_tb,
        "total_tb": max(total_tb, 0.01),
        "used_pct": used_pct,
        "drives": drives,
    }


def collect_host_telemetry(workspace_path: str = ".") -> Dict[str, Any]:
    """Collect a single cohesive snapshot of live PC CPU, RAM, storage, OS, and PyTorch accelerator."""
    cpu_pct = sample_cpu_pct()
    cpu_cores = os.cpu_count() or 4
    ram_used_gb, ram_total_gb, ram_pct = host_memory_gb()
    disk = host_storage_stats(workspace_path)

    device_name = f"CPU ({cpu_cores} cores)"
    cuda_available = False
    try:
        import torch

        cuda_available = torch.cuda.is_available()
        if cuda_available:
            device_name = torch.cuda.get_device_name(0)
    except Exception:
        pass

    with _LOCK:
        _CPU_TREND.append(cpu_pct)
        _RAM_TREND.append(ram_pct)
        _STORAGE_TREND.append(disk["used_pct"])
        cpu_hist = list(_CPU_TREND)
        ram_hist = list(_RAM_TREND)
        disk_hist = list(_STORAGE_TREND)

    while len(cpu_hist) < 12:
        cpu_hist.insert(0, cpu_hist[0])
    while len(ram_hist) < 12:
        ram_hist.insert(0, ram_hist[0])
    while len(disk_hist) < 12:
        disk_hist.insert(0, disk_hist[0])

    return {
        "cpu_pct": cpu_pct,
        "cpu_cores": cpu_cores,
        "ram_used_gb": ram_used_gb,
        "ram_total_gb": ram_total_gb,
        "ram_pct": ram_pct,
        "disk_used_gb": disk["used_gb"],
        "disk_total_gb": disk["total_gb"],
        "disk_used_tb": disk["used_tb"],
        "disk_total_tb": disk["total_tb"],
        "disk_pct": disk["used_pct"],
        "drives": disk["drives"],
        "os_label": f"{platform.system()} {platform.release()}",
        "hostname": platform.node(),
        "device_name": device_name,
        "cuda_available": cuda_available,
        "cpu_trend": [{"t": str(i), "v": v} for i, v in enumerate(cpu_hist)],
        "ram_trend": [{"t": str(i), "v": v} for i, v in enumerate(ram_hist)],
        "storage_trend": [{"t": str(i), "v": v} for i, v in enumerate(disk_hist)],
    }
