"""Cross-platform live host PC / cloud container telemetry (CPU, RAM, Storage, GPUs)."""

from __future__ import annotations

import collections
import os
import platform
import shutil
import threading
import time
from typing import Any, Deque, Dict, List, Optional, Tuple

from app.services.gpu_telemetry import collect_gpu_telemetry

_LOCK = threading.Lock()
_LAST_CPU_TIMES: Optional[Tuple[int, int, int]] = None
_LAST_LINUX_CPU: Optional[Tuple[int, int]] = None
_LAST_CGROUP_CPU: Optional[Tuple[int, float]] = None
_LAST_CPU_PCT: int = 12
_CPU_TREND: Deque[int] = collections.deque(maxlen=12)
_RAM_TREND: Deque[int] = collections.deque(maxlen=12)
_STORAGE_TREND: Deque[int] = collections.deque(maxlen=12)


def _read_int_file(path: str) -> Optional[int]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = f.read().strip()
        if not raw or raw == "max":
            return None
        return int(float(raw))
    except OSError:
        return None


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


def _read_proc_stat_totals() -> Optional[Tuple[int, int]]:
    try:
        with open("/proc/stat", "r", encoding="utf-8") as f:
            first = f.readline().strip()
        if not first.startswith("cpu "):
            return None
        vals = [int(x) for x in first.split()[1:]]
        idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
        total = sum(vals)
        return idle, total
    except Exception:
        return None


def _cgroup_vcpu_limit() -> Optional[float]:
    if os.name == "nt":
        return None
    # Cgroup v2: /sys/fs/cgroup/cpu.max -> "<quota> <period>"
    try:
        with open("/sys/fs/cgroup/cpu.max", "r", encoding="utf-8") as f:
            parts = f.read().strip().split()
        if len(parts) == 2 and parts[0] != "max":
            quota = int(parts[0])
            period = max(1, int(parts[1]))
            return round(quota / period, 2)
    except OSError:
        pass
    # Cgroup v1
    quota = _read_int_file("/sys/fs/cgroup/cpu/cpu.cfs_quota_us")
    period = _read_int_file("/sys/fs/cgroup/cpu/cpu.cfs_period_us")
    if quota and quota > 0 and period and period > 0:
        return round(quota / period, 2)
    return None


def _read_cgroup_cpu_usage_us() -> Optional[int]:
    if os.name == "nt":
        return None
    try:
        with open("/sys/fs/cgroup/cpu.stat", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("usage_usec "):
                    return int(line.split()[1])
    except OSError:
        pass
    ns = _read_int_file("/sys/fs/cgroup/cpuacct/cpuacct.usage")
    if ns is not None and ns >= 0:
        return ns // 1000
    return None


def sample_cpu_pct() -> int:
    """Return live host or container CPU utilization percentage (0-100)."""
    global _LAST_CPU_TIMES, _LAST_LINUX_CPU, _LAST_CGROUP_CPU, _LAST_CPU_PCT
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

        # Prefer container cgroup usage delta when cgroup vCPU quota exists (Render, Docker, K8s)
        vcpu_cap = _cgroup_vcpu_limit()
        cg_us = _read_cgroup_cpu_usage_us()
        if vcpu_cap and cg_us is not None:
            now_mono = time.monotonic()
            prev_cg = _LAST_CGROUP_CPU
            if prev_cg is None:
                time.sleep(0.05)
                cg_us2 = _read_cgroup_cpu_usage_us()
                now_mono2 = time.monotonic()
                if cg_us2 is not None and now_mono2 > now_mono:
                    _LAST_CGROUP_CPU = (cg_us2, now_mono2)
                    dt_us = (now_mono2 - now_mono) * 1_000_000.0 * max(0.1, vcpu_cap)
                    pct = round(((cg_us2 - cg_us) / max(1.0, dt_us)) * 100.0)
                    _LAST_CPU_PCT = max(1, min(100, pct))
                    return _LAST_CPU_PCT
            elif now_mono > prev_cg[1]:
                _LAST_CGROUP_CPU = (cg_us, now_mono)
                dt_us = (now_mono - prev_cg[1]) * 1_000_000.0 * max(0.1, vcpu_cap)
                pct = round(((cg_us - prev_cg[0]) / max(1.0, dt_us)) * 100.0)
                _LAST_CPU_PCT = max(1, min(100, pct))
                return _LAST_CPU_PCT

        # Linux /proc/stat instantaneous CPU busy ratio
        prev_l = _LAST_LINUX_CPU
        if prev_l is None:
            prev_l = _read_proc_stat_totals()
            if prev_l is not None:
                time.sleep(0.05)
        curr_l = _read_proc_stat_totals()
        if prev_l is not None and curr_l is not None:
            d_idle = max(0, curr_l[0] - prev_l[0])
            d_tot = max(0, curr_l[1] - prev_l[1])
            _LAST_LINUX_CPU = curr_l
            if d_tot > 0:
                pct = round(((d_tot - d_idle) / d_tot) * 100)
                _LAST_CPU_PCT = max(1, min(100, pct))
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
    """Return (used_gb, total_gb, used_pct), honoring Docker/Render cgroup limits when capped."""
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

        # Check physical /proc/meminfo first
        phys_used_gb, phys_total_gb = 4.0, 16.0
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            info: Dict[str, int] = {}
            for line in f:
                parts = line.split(":")
                if len(parts) == 2:
                    info[parts[0].strip()] = int(parts[1].strip().split()[0])
            total_kb = info.get("MemTotal", 8 * 1024 * 1024)
            avail_kb = info.get("MemAvailable", info.get("MemFree", 4 * 1024 * 1024))
            phys_used_gb = (total_kb - avail_kb) / (1024 ** 2)
            phys_total_gb = total_kb / (1024 ** 2)

        # Check Linux container cgroup v2 / v1 cap (Render, Railway, Docker, Kubernetes)
        cg_max_b = _read_int_file("/sys/fs/cgroup/memory.max")
        cg_cur_b = _read_int_file("/sys/fs/cgroup/memory.current")
        if cg_max_b and cg_cur_b is not None and 0 < cg_max_b < (phys_total_gb * (1024 ** 3) * 0.98):
            total_gb = cg_max_b / (1024 ** 3)
            used_gb = cg_cur_b / (1024 ** 3)
            pct = round((used_gb / max(0.05, total_gb)) * 100)
            return round(used_gb, 2), round(total_gb, 2), max(1, min(100, pct))

        cg1_max_b = _read_int_file("/sys/fs/cgroup/memory/memory.limit_in_bytes")
        cg1_cur_b = _read_int_file("/sys/fs/cgroup/memory/memory.usage_in_bytes")
        if cg1_max_b and cg1_cur_b is not None and 0 < cg1_max_b < (phys_total_gb * (1024 ** 3) * 0.98):
            total_gb = cg1_max_b / (1024 ** 3)
            used_gb = cg1_cur_b / (1024 ** 3)
            pct = round((used_gb / max(0.05, total_gb)) * 100)
            return round(used_gb, 2), round(total_gb, 2), max(1, min(100, pct))

        pct = round((phys_used_gb / max(0.1, phys_total_gb)) * 100)
        return round(phys_used_gb, 2), round(phys_total_gb, 2), max(1, min(100, pct))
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
    """Measure live physical PC or container disk storage across volumes."""
    drives: List[Dict[str, Any]] = []
    total_bytes = 0
    used_bytes = 0
    for drv in _windows_fixed_drives():
        try:
            u = shutil.disk_usage(drv)
            total_bytes += u.total
            used_bytes += u.used
            drives.append({
                "drive": drv.rstrip("\\/") or "/",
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


def collect_host_telemetry(workspace_path: str = ".", force_refresh: bool = False) -> Dict[str, Any]:
    """Collect live CPU, RAM, storage, runtime environment, and all physical GPUs."""
    cpu_pct = sample_cpu_pct()
    vcpu_cap = _cgroup_vcpu_limit()
    raw_cores = os.cpu_count() or 4
    cpu_cores = max(1, round(vcpu_cap)) if vcpu_cap and vcpu_cap < raw_cores else raw_cores
    ram_used_gb, ram_total_gb, ram_pct = host_memory_gb()
    disk = host_storage_stats(workspace_path)
    gpu_snap = collect_gpu_telemetry(force_refresh=force_refresh)
    gpus = gpu_snap.get("gpus", [])
    env_info = gpu_snap.get("environment") or {}

    cuda_available = bool(gpu_snap.get("cuda_available"))
    if cuda_available and gpus:
        cuda_gpus = [g["name"] for g in gpus if g.get("pytorch_cuda_active")]
        device_name = cuda_gpus[0] if cuda_gpus else gpus[0]["name"]
    elif gpus:
        device_name = f"CPU ({cpu_cores} cores) · " + " + ".join(str(g["name"]) for g in gpus[:2])
    else:
        env_tag = env_info.get("provider") or "CPU"
        device_name = f"CPU ({vcpu_cap or cpu_cores} vCPU · {env_tag})"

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
        "vcpu_limit": vcpu_cap,
        "ram_used_gb": ram_used_gb,
        "ram_total_gb": ram_total_gb,
        "ram_pct": ram_pct,
        "disk_used_gb": disk["used_gb"],
        "disk_total_gb": disk["total_gb"],
        "disk_used_tb": disk["used_tb"],
        "disk_total_tb": disk["total_tb"],
        "disk_pct": disk["used_pct"],
        "drives": disk["drives"],
        "os_label": env_info.get("label") or f"{platform.system()} {platform.release()}",
        "hostname": platform.node(),
        "environment": env_info,
        "probe_sources": gpu_snap.get("probe_sources", []),
        "probe_note": gpu_snap.get("probe_note", ""),
        "device_name": device_name,
        "cuda_available": cuda_available,
        "mps_available": bool(gpu_snap.get("mps_available")),
        "torch_version": gpu_snap.get("torch_version"),
        "gpus": gpus,
        "gpu_count": gpu_snap.get("gpu_count", len(gpus)),
        "dedicated_gpu_count": gpu_snap.get("dedicated_count", 0),
        "integrated_gpu_count": gpu_snap.get("integrated_count", 0),
        "gpu_util_pct": gpu_snap.get("aggregate_util_pct", 0),
        "total_vram_gb": gpu_snap.get("total_vram_gb", 0.0),
        "used_vram_gb": gpu_snap.get("used_vram_gb", 0.0),
        "gpu_trend": gpu_snap.get("trend", []),
        "acpi_temp_c": gpu_snap.get("acpi_temp_c"),
        "cpu_trend": [{"t": str(i), "v": v} for i, v in enumerate(cpu_hist)],
        "ram_trend": [{"t": str(i), "v": v} for i, v in enumerate(ram_hist)],
        "storage_trend": [{"t": str(i), "v": v} for i, v in enumerate(disk_hist)],
    }
