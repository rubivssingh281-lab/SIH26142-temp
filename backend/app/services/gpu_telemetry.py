"""Live cross-platform hardware GPU discovery and sensor telemetry.

Enumerates ALL physical GPUs present on any host environment:
  - Windows: DXGI (`dxgi.dll`) + NVML (`nvml.dll` / `nvidia-smi`) + AMD ADL (`atiadlxx.dll`) + Windows PDH counters
  - Linux Bare-Metal / Private Server / Docker / Render GPU: NVML (`libnvidia-ml.so.1` / `nvidia-smi`),
    `rocm-smi`, plus direct kernel sysfs (`/sys/class/drm/card*/device`, `/sys/class/hwmon`,
    `/sys/bus/pci/devices`, optional `lspci` names) for BOTH Dedicated dGPUs and Integrated iGPUs
  - macOS: `system_profiler SPDisplaysDataType -json` (Apple Silicon Unified GPU / Discrete)
  - Cloud / CPU-Only Containers (Render, Railway, Fly.io, Cloud Run, Kubernetes): detects container
    runtime honestly without fabricated GPUs and exposes exact probe diagnostics.
"""

from __future__ import annotations

import collections
import ctypes
import glob
import json
import logging
import os
import platform
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

_LOCK = threading.Lock()
_CACHE_TTL_SEC = 1.2
_LAST_SNAPSHOT: Optional[Dict[str, Any]] = None
_LAST_SNAPSHOT_TS: float = 0.0
_AGG_GPU_TREND: Deque[int] = collections.deque(maxlen=24)
_PER_GPU_TREND: Dict[str, Deque[int]] = {}

_STATIC_CAPS_TTL_SEC = 120.0
_LAST_STATIC_TS: float = 0.0
_CACHED_WMI_DRIVERS: Dict[str, Dict[str, str]] = {}
_CACHED_NVIDIA_STATIC: Dict[int, Dict[str, Any]] = {}
_CACHED_LSPCI_GPUS: Dict[str, str] = {}
_CACHED_MAC_GPUS: List[Dict[str, Any]] = []

# ADL_PMLOG_SENSORS indices from AMD Display Library (adl_defines.h)
_ADL_SENSOR_CLK_GFXCLK = 1
_ADL_SENSOR_CLK_MEMCLK = 2
_ADL_SENSOR_CLK_SOCCLK = 3
_ADL_SENSOR_TEMP_EDGE = 8
_ADL_SENSOR_FAN_RPM = 14
_ADL_SENSOR_FAN_PCT = 15
_ADL_SENSOR_ACTIVITY_GFX = 19
_ADL_SENSOR_ASIC_POWER = 23
_ADL_SENSOR_TEMP_GFX = 28
_ADL_SENSOR_TEMP_SOC = 29
_ADL_SENSOR_GFX_POWER = 30
_ADL_SENSOR_TEMP_CPU = 32

_VENDOR_NAMES = {
    0x10DE: "NVIDIA",
    0x1002: "AMD",
    0x8086: "Intel",
    0x1414: "Microsoft",
    0x1AF4: "Red Hat / VirtIO",
    0x15AD: "VMware",
    0x1234: "QEMU",
    0x106B: "Apple",
}

_INTEGRATED_KEYWORDS = (
    "uhd graphics",
    "iris",
    "hd graphics",
    "radeon(tm) graphics",
    "780m",
    "760m",
    "740m",
    "680m",
    "660m",
    "vega",
    "integrated",
    "apu",
    "raphael",
    "phoenix",
    "rembrandt",
    "cezanne",
    "renoir",
    "alder lake",
    "raptor lake",
    "meteor lake",
    "lunar lake",
    "apple m",
)


def _read_text(path: str | Path) -> Optional[str]:
    try:
        return Path(path).read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return None


def _read_int(path: str | Path) -> Optional[int]:
    txt = _read_text(path)
    if txt is None or not txt:
        return None
    try:
        if txt.startswith(("0x", "0X")):
            return int(txt, 16)
        return int(float(txt))
    except ValueError:
        return None


def detect_runtime_environment() -> Dict[str, Any]:
    """Identify host OS, VM/container runtime, and cloud deployment provider accurately."""
    env = os.environ
    in_docker = os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv")
    in_cgroup_ctr = False
    if os.name != "nt":
        cg = _read_text("/proc/1/cgroup") or ""
        in_cgroup_ctr = any(k in cg for k in ("docker", "containerd", "kubepods", "lxc", "podman"))

    containerized = bool(
        in_docker
        or in_cgroup_ctr
        or env.get("RENDER")
        or env.get("RAILWAY_ENVIRONMENT")
        or env.get("FLY_APP_NAME")
        or env.get("KUBERNETES_SERVICE_HOST")
        or env.get("DYNO")
    )

    if env.get("RENDER") or env.get("RENDER_SERVICE_NAME"):
        provider = "Render Cloud"
        service = env.get("RENDER_SERVICE_NAME") or env.get("RENDER_SERVICE_ID") or "Web Service"
        label = f"Render ({service})"
    elif env.get("RAILWAY_ENVIRONMENT"):
        provider = "Railway Cloud"
        label = f"Railway ({env.get('RAILWAY_ENVIRONMENT')})"
    elif env.get("FLY_APP_NAME"):
        provider = "Fly.io"
        label = f"Fly.io ({env.get('FLY_APP_NAME')})"
    elif env.get("KUBERNETES_SERVICE_HOST"):
        provider = "Kubernetes"
        label = "Kubernetes Pod"
    elif env.get("VERCEL"):
        provider = "Vercel"
        label = "Vercel Serverless"
    elif containerized:
        provider = "Docker / Container"
        label = "Linux Container"
    elif os.name == "nt":
        provider = "Windows Host"
        label = f"{platform.system()} {platform.release()}"
    elif platform.system() == "Darwin":
        provider = "macOS Host"
        label = f"macOS {platform.mac_ver()[0] or ''}".strip()
    else:
        provider = "Linux Private / Cloud Server"
        label = f"{platform.system()} {platform.release()}"

    return {
        "provider": provider,
        "label": label,
        "containerized": containerized,
        "platform": platform.system(),
        "arch": platform.machine(),
        "kernel": platform.release(),
    }


def _classify_gpu_type(name: str, vendor_id: int, dedicated_mb: float, shared_mb: float = 0.0) -> str:
    """Classify adapter cleanly as 'dedicated' or 'integrated'."""
    low = name.lower()
    if any(k in low for k in _INTEGRATED_KEYWORDS):
        return "integrated"
    if dedicated_mb >= 2048:
        return "dedicated"
    if vendor_id == 0x10DE and any(k in low for k in ("rtx", "gtx", "quadro", "tesla", "a100", "a10", "l4", "t4", "h100", "v100", "p100")):
        return "dedicated"
    if vendor_id in (0x1AF4, 0x15AD, 0x1234, 0x1414):
        return "integrated"
    if dedicated_mb <= 1024 and (shared_mb > max(1024, dedicated_mb) or vendor_id in (0x8086, 0x1002)):
        return "integrated"
    return "dedicated" if vendor_id == 0x10DE else "integrated"


def _refresh_static_caps(force: bool = False) -> None:
    """Refresh slow-changing driver versions, PCI names, and NVIDIA ceiling specs occasionally."""
    global _LAST_STATIC_TS, _CACHED_WMI_DRIVERS, _CACHED_NVIDIA_STATIC, _CACHED_LSPCI_GPUS, _CACHED_MAC_GPUS
    now = time.monotonic()
    if not force and now - _LAST_STATIC_TS < _STATIC_CAPS_TTL_SEC and (
        _CACHED_WMI_DRIVERS or _CACHED_NVIDIA_STATIC or _CACHED_LSPCI_GPUS or _CACHED_MAC_GPUS
    ):
        return

    if os.name == "nt":
        try:
            ps = (
                "Get-CimInstance Win32_VideoController | "
                "Select-Object Name,DriverVersion,PNPDeviceID,VideoProcessor | "
                "ConvertTo-Json -Compress"
            )
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                text=True,
                timeout=6,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if res.returncode == 0 and res.stdout.strip():
                parsed = json.loads(res.stdout)
                items = parsed if isinstance(parsed, list) else [parsed]
                drv_map: Dict[str, Dict[str, str]] = {}
                for it in items:
                    nm = str(it.get("Name") or "").strip()
                    if nm:
                        drv_map[nm.lower()] = {
                            "driver_version": str(it.get("DriverVersion") or ""),
                            "pnp_device_id": str(it.get("PNPDeviceID") or ""),
                            "video_processor": str(it.get("VideoProcessor") or ""),
                        }
                _CACHED_WMI_DRIVERS = drv_map
        except Exception:
            pass
    elif platform.system() == "Linux":
        if shutil.which("lspci"):
            try:
                res = subprocess.run(["lspci", "-D", "-mm"], capture_output=True, text=True, timeout=3)
                if res.returncode == 0 and res.stdout:
                    pci_names: Dict[str, str] = {}
                    for line in res.stdout.splitlines():
                        parts = [p.strip('"') for p in line.split('" "')]
                        if len(parts) >= 4:
                            slot = parts[0].split()[0].lower()
                            cls_name = parts[0].split('"', 1)[-1] if '"' in parts[0] else ""
                            if any(k in line.lower() for k in ("vga", "3d controller", "display controller")):
                                vendor_str = parts[1].strip('"')
                                dev_str = parts[2].strip('"')
                                pci_names[slot] = f"{vendor_str} {dev_str}".strip()
                    _CACHED_LSPCI_GPUS = pci_names
            except Exception:
                pass
    elif platform.system() == "Darwin":
        if shutil.which("system_profiler"):
            try:
                res = subprocess.run(
                    ["system_profiler", "SPDisplaysDataType", "-json"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if res.returncode == 0 and res.stdout:
                    data = json.loads(res.stdout)
                    _CACHED_MAC_GPUS = data.get("SPDisplaysDataType", []) or []
            except Exception:
                pass

    if shutil.which("nvidia-smi"):
        try:
            res = subprocess.run(
                [
                    "nvidia-smi",
                    "--query-gpu=index,name,driver_version,pci.bus_id,power.limit,enforced.power.limit,clocks.max.graphics,clocks.max.memory",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=4,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
            )
            if res.returncode == 0 and res.stdout.strip():
                nv_map: Dict[int, Dict[str, Any]] = {}
                for line in res.stdout.strip().splitlines():
                    parts = [p.strip() for p in line.split(",")]
                    if len(parts) < 8:
                        continue
                    idx = int(parts[0])
                    def _num(val: str) -> Optional[float]:
                        try:
                            return round(float(val), 1)
                        except Exception:
                            return None
                    nv_map[idx] = {
                        "name": parts[1],
                        "driver_version": parts[2],
                        "pci_bus_id": parts[3],
                        "power_limit_w": _num(parts[5]) or _num(parts[4]),
                        "max_clock_graphics_mhz": _num(parts[6]),
                        "max_clock_memory_mhz": _num(parts[7]),
                    }
                _CACHED_NVIDIA_STATIC = nv_map
        except Exception:
            pass

    _LAST_STATIC_TS = now


# ---------------------------------------------------------------------------
# Persistent Windows PDH Performance Counter Reader (GPU Engine + Adapter Mem)
# ---------------------------------------------------------------------------
class _WinPdhReader:
    def __init__(self) -> None:
        self._ok = False
        self._pdh: Any = None
        self._query = ctypes.c_void_p()
        self._c_eng = ctypes.c_void_p()
        self._c_ded = ctypes.c_void_p()
        self._c_shr = ctypes.c_void_p()
        self._c_thm = ctypes.c_void_p()
        self._seeded = False
        self._lock = threading.Lock()
        self._init()

    def _init(self) -> None:
        if os.name != "nt":
            return
        try:
            pdh = ctypes.windll.pdh
            q = ctypes.c_void_p()
            if pdh.PdhOpenQueryW(None, 0, ctypes.byref(q)) != 0:
                return
            c_eng = ctypes.c_void_p()
            c_ded = ctypes.c_void_p()
            c_shr = ctypes.c_void_p()
            c_thm = ctypes.c_void_p()
            pdh.PdhAddEnglishCounterW(q, "\\GPU Engine(*)\\Utilization Percentage", 0, ctypes.byref(c_eng))
            pdh.PdhAddEnglishCounterW(q, "\\GPU Adapter Memory(*)\\Dedicated Usage", 0, ctypes.byref(c_ded))
            pdh.PdhAddEnglishCounterW(q, "\\GPU Adapter Memory(*)\\Shared Usage", 0, ctypes.byref(c_shr))
            pdh.PdhAddEnglishCounterW(q, "\\Thermal Zone Information(*)\\Temperature", 0, ctypes.byref(c_thm))
            pdh.PdhCollectQueryData(q)
            self._pdh = pdh
            self._query = q
            self._c_eng = c_eng
            self._c_ded = c_ded
            self._c_shr = c_shr
            self._c_thm = c_thm
            self._ok = True
        except Exception:
            self._ok = False

    def _read_array(self, counter_handle: ctypes.c_void_p) -> List[Tuple[str, float]]:
        import ctypes.wintypes as w

        class PDH_FMT_COUNTERVALUE(ctypes.Structure):
            _fields_ = [("CStatus", w.DWORD), ("_pad", w.DWORD), ("doubleValue", ctypes.c_double)]

        class PDH_FMT_COUNTERVALUE_ITEM_W(ctypes.Structure):
            _fields_ = [("szName", w.LPWSTR), ("FmtValue", PDH_FMT_COUNTERVALUE)]

        if not counter_handle:
            return []
        buf_sz = w.DWORD(0)
        item_cnt = w.DWORD(0)
        PDH_FMT_DOUBLE = 0x00000200
        self._pdh.PdhGetFormattedCounterArrayW(
            counter_handle, PDH_FMT_DOUBLE, ctypes.byref(buf_sz), ctypes.byref(item_cnt), None
        )
        if buf_sz.value == 0:
            return []
        buf = ctypes.create_string_buffer(buf_sz.value)
        rc = self._pdh.PdhGetFormattedCounterArrayW(
            counter_handle, PDH_FMT_DOUBLE, ctypes.byref(buf_sz), ctypes.byref(item_cnt), buf
        )
        if rc != 0:
            return []
        items = ctypes.cast(buf, ctypes.POINTER(PDH_FMT_COUNTERVALUE_ITEM_W))
        out: List[Tuple[str, float]] = []
        for i in range(item_cnt.value):
            nm = items[i].szName or ""
            val = float(items[i].FmtValue.doubleValue)
            out.append((nm, val))
        return out

    def sample(self) -> Dict[str, Any]:
        with self._lock:
            if not self._ok:
                return {"ded_mb": {}, "shr_mb": {}, "util_pct": {}, "engines": {}, "acpi_temp_c": None}
            if not self._seeded:
                time.sleep(0.08)
                self._seeded = True
            rc = self._pdh.PdhCollectQueryData(self._query)
            if rc != 0:
                return {"ded_mb": {}, "shr_mb": {}, "util_pct": {}, "engines": {}, "acpi_temp_c": None}

            ded_mb: Dict[str, float] = {}
            for nm, val in self._read_array(self._c_ded):
                luid_key = _extract_luid(nm)
                if luid_key:
                    ded_mb[luid_key] = round(max(0.0, val) / (1024 ** 2), 1)

            shr_mb: Dict[str, float] = {}
            for nm, val in self._read_array(self._c_shr):
                luid_key = _extract_luid(nm)
                if luid_key:
                    shr_mb[luid_key] = round(max(0.0, val) / (1024 ** 2), 1)

            eng_by_luid: Dict[str, Dict[str, float]] = {}
            for nm, val in self._read_array(self._c_eng):
                if val <= 0.0:
                    continue
                luid_key = _extract_luid(nm)
                if not luid_key:
                    continue
                eng_type = nm.split("engtype_")[-1] if "engtype_" in nm else "Other"
                bucket = eng_by_luid.setdefault(luid_key, {})
                bucket[eng_type] = min(100.0, bucket.get(eng_type, 0.0) + val)

            util_pct: Dict[str, int] = {}
            engines_clean: Dict[str, Dict[str, float]] = {}
            for luid_key, bucket in eng_by_luid.items():
                peak = max(bucket.values()) if bucket else 0.0
                util_pct[luid_key] = max(0, min(100, round(peak)))
                engines_clean[luid_key] = {k: round(v, 1) for k, v in bucket.items()}

            temps = []
            for _, val in self._read_array(self._c_thm):
                if 250.0 <= val <= 400.0:
                    temps.append(round(val - 273.15, 1))
            acpi_temp_c = max(temps) if temps else None

            return {
                "ded_mb": ded_mb,
                "shr_mb": shr_mb,
                "util_pct": util_pct,
                "engines": engines_clean,
                "acpi_temp_c": acpi_temp_c,
            }


def _extract_luid(instance_name: str) -> str:
    low = instance_name.lower()
    idx = low.find("luid_0x")
    if idx < 0:
        return ""
    parts = low[idx:].split("_")
    if len(parts) >= 3:
        return f"{parts[1]}_{parts[2]}"
    return ""


_PDH_READER: Optional[_WinPdhReader] = None


def _get_pdh_reader() -> _WinPdhReader:
    global _PDH_READER
    if _PDH_READER is None:
        _PDH_READER = _WinPdhReader()
    return _PDH_READER


# ---------------------------------------------------------------------------
# Windows DXGI Adapter Enumeration (<2ms)
# ---------------------------------------------------------------------------
def _enum_dxgi_adapters() -> List[Dict[str, Any]]:
    if os.name != "nt":
        return []
    try:
        import ctypes.wintypes as w

        class LUID(ctypes.Structure):
            _fields_ = [("LowPart", w.DWORD), ("HighPart", w.LONG)]

        class DXGI_ADAPTER_DESC1(ctypes.Structure):
            _fields_ = [
                ("Description", w.WCHAR * 128),
                ("VendorId", w.UINT),
                ("DeviceId", w.UINT),
                ("SubSysId", w.UINT),
                ("Revision", w.UINT),
                ("DedicatedVideoMemory", ctypes.c_size_t),
                ("DedicatedSystemMemory", ctypes.c_size_t),
                ("SharedSystemMemory", ctypes.c_size_t),
                ("AdapterLuid", LUID),
                ("Flags", w.UINT),
            ]

        class GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", w.ULONG),
                ("Data2", w.USHORT),
                ("Data3", w.USHORT),
                ("Data4", w.BYTE * 8),
            ]

        iid_factory1 = GUID(0x770AAE78, 0xF26F, 0x4DBA, (w.BYTE * 8)(0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87))
        dxgi = ctypes.windll.dxgi
        factory = ctypes.c_void_p()
        if dxgi.CreateDXGIFactory1(ctypes.byref(iid_factory1), ctypes.byref(factory)) != 0:
            return []

        vtbl = ctypes.cast(ctypes.cast(factory, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        enum_adapters1 = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, w.UINT, ctypes.POINTER(ctypes.c_void_p))(vtbl[12])
        release_factory = ctypes.WINFUNCTYPE(w.ULONG, ctypes.c_void_p)(vtbl[2])

        adapters: List[Dict[str, Any]] = []
        idx = 0
        try:
            while True:
                adapter = ctypes.c_void_p()
                if enum_adapters1(factory, idx, ctypes.byref(adapter)) != 0:
                    break
                avtbl = ctypes.cast(ctypes.cast(adapter, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
                get_desc1 = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(DXGI_ADAPTER_DESC1))(avtbl[10])
                release_adapter = ctypes.WINFUNCTYPE(w.ULONG, ctypes.c_void_p)(avtbl[2])
                desc = DXGI_ADAPTER_DESC1()
                rc = get_desc1(adapter, ctypes.byref(desc))
                release_adapter(adapter)
                if rc == 0 and (desc.Flags & 2) == 0:
                    ded_mb = round(desc.DedicatedVideoMemory / (1024 ** 2), 1)
                    shr_mb = round(desc.SharedSystemMemory / (1024 ** 2), 1)
                    luid_str = f"0x{desc.AdapterLuid.HighPart & 0xffffffff:08x}_0x{desc.AdapterLuid.LowPart:08x}".lower()
                    adapters.append({
                        "dxgi_index": len(adapters),
                        "name": str(desc.Description).strip(),
                        "vendor_id": int(desc.VendorId),
                        "vendor": _VENDOR_NAMES.get(int(desc.VendorId), f"0x{int(desc.VendorId):04X}"),
                        "device_id": f"0x{int(desc.DeviceId):04X}",
                        "luid": luid_str,
                        "dedicated_total_mb": ded_mb,
                        "shared_total_mb": shr_mb,
                        "gpu_type": _classify_gpu_type(str(desc.Description), int(desc.VendorId), ded_mb, shr_mb),
                    })
                idx += 1
        finally:
            release_factory(factory)
        return adapters
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Cross-Platform NVIDIA NVML Probe (nvml.dll / libnvidia-ml.so.1 / nvidia-smi)
# ---------------------------------------------------------------------------
def _query_nvml_gpus() -> List[Dict[str, Any]]:
    c_uint = ctypes.c_uint
    c_ulonglong = ctypes.c_ulonglong

    nvml = None
    for lib_name in ("nvml.dll", "libnvidia-ml.so.1", "libnvidia-ml.so"):
        try:
            nvml = ctypes.windll.LoadLibrary(lib_name) if os.name == "nt" else ctypes.CDLL(lib_name)
            break
        except Exception:
            continue
    if nvml is None:
        return _query_nvidia_smi_fallback()

    class NVML_UTIL(ctypes.Structure):
        _fields_ = [("gpu", c_uint), ("memory", c_uint)]

    class NVML_MEM(ctypes.Structure):
        _fields_ = [("total", c_ulonglong), ("free", c_ulonglong), ("used", c_ulonglong)]

    class NVML_PCI(ctypes.Structure):
        _fields_ = [
            ("busIdLegacy", ctypes.c_char * 16),
            ("domain", c_uint),
            ("bus", c_uint),
            ("device", c_uint),
            ("pciDeviceId", c_uint),
            ("pciSubSystemId", c_uint),
            ("busId", ctypes.c_char * 32),
        ]

    try:
        if nvml.nvmlInit_v2() != 0:
            return _query_nvidia_smi_fallback()
        count = c_uint(0)
        if nvml.nvmlDeviceGetCount_v2(ctypes.byref(count)) != 0:
            return []
        gpus: List[Dict[str, Any]] = []
        for idx in range(count.value):
            h = ctypes.c_void_p()
            if nvml.nvmlDeviceGetHandleByIndex_v2(idx, ctypes.byref(h)) != 0:
                continue
            buf = ctypes.create_string_buffer(128)
            nvml.nvmlDeviceGetName(h, buf, 128)
            name = buf.value.decode("utf-8", errors="ignore").strip()

            temp = c_uint(0)
            temp_c = float(temp.value) if nvml.nvmlDeviceGetTemperature(h, 0, ctypes.byref(temp)) == 0 else None

            pwr = c_uint(0)
            power_draw_w = round(pwr.value / 1000.0, 2) if nvml.nvmlDeviceGetPowerUsage(h, ctypes.byref(pwr)) == 0 else None

            plim = c_uint(0)
            power_limit_w = round(plim.value / 1000.0, 1) if nvml.nvmlDeviceGetPowerManagementLimit(h, ctypes.byref(plim)) == 0 else None

            fan = c_uint(0)
            fan_pct = int(fan.value) if nvml.nvmlDeviceGetFanSpeed(h, ctypes.byref(fan)) == 0 else None

            util = NVML_UTIL()
            u_ok = nvml.nvmlDeviceGetUtilizationRates(h, ctypes.byref(util)) == 0

            mem = NVML_MEM()
            m_ok = nvml.nvmlDeviceGetMemoryInfo(h, ctypes.byref(mem)) == 0

            clk_g = c_uint(0)
            clk_m = c_uint(0)
            clk_gfx = int(clk_g.value) if nvml.nvmlDeviceGetClockInfo(h, 0, ctypes.byref(clk_g)) == 0 else None
            clk_mem = int(clk_m.value) if nvml.nvmlDeviceGetClockInfo(h, 2, ctypes.byref(clk_m)) == 0 else None

            pstate_val = c_uint(0)
            pstate = f"P{pstate_val.value}" if nvml.nvmlDeviceGetPerformanceState(h, ctypes.byref(pstate_val)) == 0 else None

            pci = NVML_PCI()
            pci_bus_id = None
            if hasattr(nvml, "nvmlDeviceGetPciInfo_v3") and nvml.nvmlDeviceGetPciInfo_v3(h, ctypes.byref(pci)) == 0:
                pci_bus_id = pci.busId.decode("utf-8", errors="ignore").strip().lower() or None

            drv_buf = ctypes.create_string_buffer(80)
            drv_str = None
            if hasattr(nvml, "nvmlSystemGetDriverVersion") and nvml.nvmlSystemGetDriverVersion(drv_buf, 80) == 0:
                drv_str = drv_buf.value.decode("utf-8", errors="ignore").strip() or None

            caps = _CACHED_NVIDIA_STATIC.get(idx, {})
            gpus.append({
                "index": idx,
                "name": name,
                "vendor_id": 0x10DE,
                "vendor": "NVIDIA",
                "gpu_type": "dedicated",
                "temperature_c": temp_c,
                "power_draw_w": power_draw_w,
                "power_limit_w": power_limit_w or caps.get("power_limit_w"),
                "fan_speed_pct": fan_pct,
                "utilization_pct": int(util.gpu) if u_ok else None,
                "memory_util_pct": int(util.memory) if u_ok else None,
                "vram_used_mb": round(mem.used / (1024 ** 2), 1) if m_ok else None,
                "vram_total_mb": round(mem.total / (1024 ** 2), 1) if m_ok else None,
                "clock_graphics_mhz": clk_gfx,
                "clock_max_graphics_mhz": caps.get("max_clock_graphics_mhz"),
                "clock_memory_mhz": clk_mem,
                "clock_max_memory_mhz": caps.get("max_clock_memory_mhz"),
                "driver_version": drv_str or caps.get("driver_version"),
                "pci_bus_id": pci_bus_id or caps.get("pci_bus_id"),
                "pstate": pstate,
                "source": "NVML",
            })
        return gpus
    except Exception:
        return _query_nvidia_smi_fallback()
    finally:
        try:
            nvml.nvmlShutdown()
        except Exception:
            pass


def _query_nvidia_smi_fallback() -> List[Dict[str, Any]]:
    if not shutil.which("nvidia-smi"):
        return []
    try:
        res = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=index,name,temperature.gpu,power.draw,power.limit,fan.speed,utilization.gpu,utilization.memory,memory.used,memory.total,clocks.current.graphics,clocks.max.graphics,clocks.current.memory,clocks.max.memory,driver_version,pci.bus_id,pstate",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=4,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return []
        out: List[Dict[str, Any]] = []
        for line in res.stdout.strip().splitlines():
            p = [x.strip() for x in line.split(",")]
            if len(p) < 17:
                continue
            def _f(v: str) -> Optional[float]:
                try:
                    return round(float(v), 2)
                except Exception:
                    return None
            def _i(v: str) -> Optional[int]:
                try:
                    return round(float(v))
                except Exception:
                    return None
            out.append({
                "index": int(p[0]),
                "name": p[1],
                "vendor_id": 0x10DE,
                "vendor": "NVIDIA",
                "gpu_type": "dedicated",
                "temperature_c": _f(p[2]),
                "power_draw_w": _f(p[3]),
                "power_limit_w": _f(p[4]),
                "fan_speed_pct": _i(p[5]),
                "utilization_pct": _i(p[6]),
                "memory_util_pct": _i(p[7]),
                "vram_used_mb": _f(p[8]),
                "vram_total_mb": _f(p[9]),
                "clock_graphics_mhz": _i(p[10]),
                "clock_max_graphics_mhz": _f(p[11]),
                "clock_memory_mhz": _i(p[12]),
                "clock_max_memory_mhz": _f(p[13]),
                "driver_version": p[14],
                "pci_bus_id": p[15].lower(),
                "pstate": None if "N/A" in p[16] else p[16],
                "source": "nvidia-smi",
            })
        return out
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Native AMD Display Library (atiadlxx.dll) Probe on Windows (<2ms)
# ---------------------------------------------------------------------------
def _query_amd_adl_gpus() -> List[Dict[str, Any]]:
    if os.name != "nt":
        return []
    try:
        adl = ctypes.CDLL("atiadlxx.dll")
        msvcrt = ctypes.CDLL("msvcrt")
        msvcrt.malloc.restype = ctypes.c_void_p
        msvcrt.malloc.argtypes = [ctypes.c_size_t]
    except Exception:
        return []

    malloc_cb = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_int)(lambda sz: msvcrt.malloc(sz))
    ctx = ctypes.c_void_p()
    try:
        if adl.ADL2_Main_Control_Create(malloc_cb, 1, ctypes.byref(ctx)) != 0:
            return []
        num = ctypes.c_int(0)
        if adl.ADL2_Adapter_NumberOfAdapters_Get(ctx, ctypes.byref(num)) != 0 or num.value <= 0:
            return []

        class AdapterInfo(ctypes.Structure):
            _fields_ = [
                ("iSize", ctypes.c_int),
                ("iAdapterIndex", ctypes.c_int),
                ("strUDID", ctypes.c_char * 256),
                ("iBusNumber", ctypes.c_int),
                ("iDeviceNumber", ctypes.c_int),
                ("iFunctionNumber", ctypes.c_int),
                ("iVendorID", ctypes.c_int),
                ("strAdapterName", ctypes.c_char * 256),
                ("strDisplayName", ctypes.c_char * 256),
                ("iPresent", ctypes.c_int),
                ("iExist", ctypes.c_int),
                ("strDriverPath", ctypes.c_char * 256),
                ("strDriverPathExt", ctypes.c_char * 256),
                ("strPNPString", ctypes.c_char * 256),
                ("iOSDisplayIndex", ctypes.c_int),
            ]

        class ADLSingleSensorData(ctypes.Structure):
            _fields_ = [("supported", ctypes.c_int), ("value", ctypes.c_int)]

        class ADLPMLogDataOutput(ctypes.Structure):
            _fields_ = [("size", ctypes.c_int), ("sensors", ADLSingleSensorData * 256)]

        infos = (AdapterInfo * num.value)()
        for i in range(num.value):
            infos[i].iSize = ctypes.sizeof(AdapterInfo)
        if adl.ADL2_Adapter_AdapterInfo_Get(ctx, infos, ctypes.sizeof(infos)) != 0:
            return []

        seen_bus: set[int] = set()
        results: List[Dict[str, Any]] = []
        for i in range(num.value):
            pnp = infos[i].strPNPString.decode("utf-8", errors="ignore")
            if "VEN_1002" not in pnp.upper():
                continue
            if infos[i].iBusNumber in seen_bus:
                continue
            seen_bus.add(infos[i].iBusNumber)

            pmlog = ADLPMLogDataOutput(size=ctypes.sizeof(ADLPMLogDataOutput))
            rc = adl.ADL2_New_QueryPMLogData_Get(ctx, infos[i].iAdapterIndex, ctypes.byref(pmlog))
            if rc != 0:
                continue

            def _val(sid: int) -> Optional[int]:
                s = pmlog.sensors[sid]
                return int(s.value) if s.supported else None

            temp_c = next(
                (x for x in (
                    _val(_ADL_SENSOR_TEMP_EDGE),
                    _val(_ADL_SENSOR_TEMP_GFX),
                    _val(_ADL_SENSOR_TEMP_SOC),
                    _val(_ADL_SENSOR_TEMP_CPU),
                ) if x is not None),
                None,
            )
            gfx_pwr = _val(_ADL_SENSOR_GFX_POWER)
            asic_pwr = _val(_ADL_SENSOR_ASIC_POWER)
            power_draw_w = float(gfx_pwr) if gfx_pwr is not None else (float(asic_pwr) if asic_pwr is not None else None)

            results.append({
                "name": infos[i].strAdapterName.decode("utf-8", errors="ignore").strip(),
                "pci_bus_id": f"0000:{infos[i].iBusNumber:02x}:{infos[i].iDeviceNumber:02x}.{infos[i].iFunctionNumber}",
                "clock_graphics_mhz": _val(_ADL_SENSOR_CLK_GFXCLK),
                "clock_memory_mhz": _val(_ADL_SENSOR_CLK_MEMCLK),
                "clock_soc_mhz": _val(_ADL_SENSOR_CLK_SOCCLK),
                "temperature_c": float(temp_c) if temp_c is not None else None,
                "temperature_cpu_c": float(_val(_ADL_SENSOR_TEMP_CPU)) if _val(_ADL_SENSOR_TEMP_CPU) is not None else None,
                "temperature_soc_c": float(_val(_ADL_SENSOR_TEMP_SOC)) if _val(_ADL_SENSOR_TEMP_SOC) is not None else None,
                "utilization_pct": _val(_ADL_SENSOR_ACTIVITY_GFX),
                "power_draw_w": power_draw_w,
                "asic_power_w": float(asic_pwr) if asic_pwr is not None else None,
                "fan_rpm": _val(_ADL_SENSOR_FAN_RPM),
                "fan_speed_pct": _val(_ADL_SENSOR_FAN_PCT),
                "source": "AMD ADL",
            })
        return results
    except Exception:
        return []
    finally:
        try:
            adl.ADL2_Main_Control_Destroy(ctx)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Linux sysfs (/sys/class/drm + hwmon + thermal + rocm-smi) Probe
# ---------------------------------------------------------------------------
def _query_linux_thermal_c(sys_root: str = "/sys") -> Optional[float]:
    temps: List[float] = []
    for path in glob.glob(f"{sys_root}/class/thermal/thermal_zone*/temp"):
        val = _read_int(path)
        if val is not None and 5000 <= val <= 130000:
            temps.append(round(val / 1000.0, 1))
    return max(temps) if temps else None


def _query_linux_drm_gpus(sys_root: str = "/sys") -> List[Dict[str, Any]]:
    """Read Linux kernel DRM & hwmon nodes directly for AMD, Intel, NVIDIA, and VM GPUs."""
    card_paths = sorted(glob.glob(f"{sys_root}/class/drm/card[0-9]*"))
    out: List[Dict[str, Any]] = []
    seen_slots: set[str] = set()

    for card_path in card_paths:
        base = os.path.basename(card_path)
        if "-" in base:  # skip card0-HDMI-A-1 connector links
            continue
        dev_dir = Path(card_path) / "device"
        if not dev_dir.exists():
            continue

        vendor_id = _read_int(dev_dir / "vendor") or 0
        device_id_num = _read_int(dev_dir / "device") or 0
        if vendor_id == 0:
            continue

        uevent = _read_text(dev_dir / "uevent") or ""
        driver_name = None
        pci_slot = None
        for line in uevent.splitlines():
            if line.startswith("DRIVER="):
                driver_name = line.split("=", 1)[1].strip()
            elif line.startswith("PCI_SLOT_NAME="):
                pci_slot = line.split("=", 1)[1].strip().lower()

        if pci_slot and pci_slot in seen_slots:
            continue
        if pci_slot:
            seen_slots.add(pci_slot)

        vendor = _VENDOR_NAMES.get(vendor_id, f"0x{vendor_id:04X}")
        lspci_name = _CACHED_LSPCI_GPUS.get(pci_slot or "")
        prod_name = _read_text(dev_dir / "product_name") or lspci_name or f"{vendor} {driver_name or 'GPU'} (0x{device_id_num:04X})"

        # AMD amdgpu sysfs telemetry
        busy_pct = _read_int(dev_dir / "gpu_busy_percent")
        vram_used_b = _read_int(dev_dir / "mem_info_vram_used")
        vram_total_b = _read_int(dev_dir / "mem_info_vram_total")
        gtt_used_b = _read_int(dev_dir / "mem_info_gtt_used")
        gtt_total_b = _read_int(dev_dir / "mem_info_gtt_total")

        # Intel i915 frequency sysfs telemetry
        intel_cur_mhz = _read_int(dev_dir.parent / "gt_cur_freq_mhz") or _read_int(dev_dir / "gt_cur_freq_mhz")
        intel_max_mhz = _read_int(dev_dir.parent / "gt_max_freq_mhz") or _read_int(dev_dir / "gt_max_freq_mhz")

        # hwmon sensors under DRM device (temp, power, fan, clocks)
        temp_c = None
        power_draw_w = None
        power_limit_w = None
        fan_rpm = None
        fan_speed_pct = None
        clk_gfx = intel_cur_mhz
        clk_max_gfx = intel_max_mhz

        for hw_dir in sorted(glob.glob(str(dev_dir / "hwmon" / "hwmon*"))):
            hp = Path(hw_dir)
            if temp_c is None:
                t_raw = _read_int(hp / "temp1_input") or _read_int(hp / "temp2_input")
                if t_raw is not None and t_raw > 1000:
                    temp_c = round(t_raw / 1000.0, 1)
            if power_draw_w is None:
                p_raw = _read_int(hp / "power1_average") or _read_int(hp / "power1_input")
                if p_raw is not None:
                    power_draw_w = round(p_raw / 1_000_000.0, 1)
            if power_limit_w is None:
                pc_raw = _read_int(hp / "power1_cap")
                if pc_raw is not None:
                    power_limit_w = round(pc_raw / 1_000_000.0, 1)
            if fan_rpm is None:
                f_raw = _read_int(hp / "fan1_input")
                if f_raw is not None and f_raw >= 0:
                    fan_rpm = f_raw
            if fan_speed_pct is None:
                pwm_raw = _read_int(hp / "pwm1")
                if pwm_raw is not None and 0 <= pwm_raw <= 255:
                    fan_speed_pct = round((pwm_raw / 255.0) * 100)
            if clk_gfx is None:
                f1 = _read_int(hp / "freq1_input")
                if f1 is not None and f1 > 1000:
                    clk_gfx = round(f1 / 1_000_000)

        vram_used_mb = round(vram_used_b / (1024 ** 2), 1) if vram_used_b is not None else 0.0
        vram_total_mb = round(vram_total_b / (1024 ** 2), 1) if vram_total_b is not None else 0.0
        shared_used_mb = round(gtt_used_b / (1024 ** 2), 1) if gtt_used_b is not None else 0.0
        shared_total_mb = round(gtt_total_b / (1024 ** 2), 1) if gtt_total_b is not None else 0.0
        gpu_type = _classify_gpu_type(prod_name, vendor_id, vram_total_mb, shared_total_mb)

        out.append({
            "card": base,
            "name": prod_name,
            "vendor_id": vendor_id,
            "vendor": vendor,
            "device_id": f"0x{device_id_num:04X}",
            "gpu_type": gpu_type,
            "pci_bus_id": pci_slot,
            "driver_version": driver_name or "kernel",
            "utilization_pct": busy_pct if busy_pct is not None else 0,
            "vram_used_mb": vram_used_mb,
            "vram_total_mb": vram_total_mb,
            "shared_used_mb": shared_used_mb,
            "shared_total_mb": shared_total_mb,
            "temperature_c": temp_c,
            "power_draw_w": power_draw_w,
            "power_limit_w": power_limit_w,
            "fan_rpm": fan_rpm,
            "fan_speed_pct": fan_speed_pct,
            "clock_graphics_mhz": clk_gfx,
            "clock_max_graphics_mhz": clk_max_gfx,
            "source": f"Linux DRM ({driver_name or 'sysfs'})",
        })
    return out


# ---------------------------------------------------------------------------
# PyTorch Accelerator Runtime Detection
# ---------------------------------------------------------------------------
def _probe_pytorch_runtime() -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "torch_version": None,
        "cuda_available": False,
        "mps_available": False,
        "cuda_device_count": 0,
        "cuda_devices": {},
    }
    try:
        import torch

        info["torch_version"] = str(torch.__version__)
        cuda_ok = bool(torch.cuda.is_available())
        info["cuda_available"] = cuda_ok
        info["mps_available"] = bool(getattr(getattr(torch, "backends", None), "mps", None) and torch.backends.mps.is_available())
        if cuda_ok:
            cnt = int(torch.cuda.device_count())
            info["cuda_device_count"] = cnt
            for idx in range(cnt):
                props = torch.cuda.get_device_properties(idx)
                info["cuda_devices"][props.name.lower()] = {
                    "cuda_index": idx,
                    "vram_allocated_mb": round(torch.cuda.memory_allocated(idx) / (1024 ** 2), 1),
                    "vram_reserved_mb": round(torch.cuda.memory_reserved(idx) / (1024 ** 2), 1),
                    "vram_total_mb": round(props.total_memory / (1024 ** 2), 1),
                    "multi_processor_count": int(props.multi_processor_count),
                }
    except Exception:
        pass
    return info


def collect_gpu_telemetry(force_refresh: bool = False) -> Dict[str, Any]:
    """Return live telemetry for EVERY physical GPU on the host (Dedicated & Integrated)."""
    global _LAST_SNAPSHOT, _LAST_SNAPSHOT_TS

    with _LOCK:
        now = time.monotonic()
        if not force_refresh and _LAST_SNAPSHOT is not None and (now - _LAST_SNAPSHOT_TS) < _CACHE_TTL_SEC:
            return _LAST_SNAPSHOT

    env_info = detect_runtime_environment()
    _refresh_static_caps(force=force_refresh)
    pt_info = _probe_pytorch_runtime()
    nv_gpus = _query_nvml_gpus()
    adl_gpus = _query_amd_adl_gpus()
    dxgi_adapters = _enum_dxgi_adapters()
    pdh_data = _get_pdh_reader().sample() if os.name == "nt" else {"ded_mb": {}, "shr_mb": {}, "util_pct": {}, "engines": {}, "acpi_temp_c": _query_linux_thermal_c()}

    probe_sources: List[str] = []
    if os.name == "nt":
        probe_sources.extend(["DXGI", "Windows PDH"])
    elif platform.system() == "Linux":
        probe_sources.extend(["sysfs:/sys/class/drm", "sysfs:/sys/class/hwmon"])
    elif platform.system() == "Darwin":
        probe_sources.append("system_profiler")
    if nv_gpus or shutil.which("nvidia-smi"):
        probe_sources.append("NVML/nvidia-smi")
    if adl_gpus:
        probe_sources.append("AMD ADL")
    probe_sources.append("PyTorch")

    unified_gpus: List[Dict[str, Any]] = []

    if dxgi_adapters:
        nv_by_name = {g["name"].lower(): g for g in nv_gpus}
        adl_by_name = {g["name"].lower(): g for g in adl_gpus}
        for idx, ad in enumerate(dxgi_adapters):
            name = ad["name"]
            low = name.lower()
            luid = ad["luid"]
            gpu_type = ad["gpu_type"]

            nv = nv_by_name.get(low) or (nv_gpus[0] if ad["vendor_id"] == 0x10DE and nv_gpus else None)
            adl = adl_by_name.get(low) or (adl_gpus[0] if ad["vendor_id"] == 0x1002 and adl_gpus else None)
            wmi_meta = _CACHED_WMI_DRIVERS.get(low, {})
            torch_dev = pt_info["cuda_devices"].get(low)

            pdh_ded = pdh_data["ded_mb"].get(luid)
            pdh_shr = pdh_data["shr_mb"].get(luid)
            pdh_util = pdh_data["util_pct"].get(luid)
            engines = pdh_data["engines"].get(luid, {})

            vram_total_mb = (nv.get("vram_total_mb") if nv else None) or ad["dedicated_total_mb"]
            vram_used_mb = nv.get("vram_used_mb") if nv else None
            if vram_used_mb is None:
                vram_used_mb = pdh_ded if pdh_ded is not None else 0.0
            shared_total_mb = ad["shared_total_mb"]
            shared_used_mb = pdh_shr if pdh_shr is not None else 0.0

            util_candidates = []
            if nv and nv.get("utilization_pct") is not None:
                util_candidates.append(int(nv["utilization_pct"]))
            if adl and adl.get("utilization_pct") is not None:
                util_candidates.append(int(adl["utilization_pct"]))
            if pdh_util is not None:
                util_candidates.append(int(pdh_util))
            utilization_pct = max(util_candidates) if util_candidates else 0

            temp_c = next(
                (x for x in (
                    nv.get("temperature_c") if nv else None,
                    adl.get("temperature_c") if adl else None,
                    pdh_data.get("acpi_temp_c"),
                ) if x is not None),
                None,
            )
            power_draw_w = next(
                (x for x in (
                    nv.get("power_draw_w") if nv else None,
                    adl.get("power_draw_w") if adl else None,
                ) if x is not None),
                None,
            )
            power_limit_w = nv.get("power_limit_w") if nv else None
            fan_speed_pct = next(
                (x for x in (
                    nv.get("fan_speed_pct") if nv else None,
                    adl.get("fan_speed_pct") if adl else None,
                ) if x is not None),
                None,
            )
            fan_rpm = adl.get("fan_rpm") if adl else None
            if fan_speed_pct is not None or fan_rpm is not None:
                fan_label = f"{fan_speed_pct}%" if fan_speed_pct is not None else f"{fan_rpm} RPM"
            elif gpu_type == "integrated":
                fan_label = "APU Shared Cooler"
            else:
                fan_label = "EC Auto (No Tach)"

            clk_gfx = next(
                (x for x in (
                    nv.get("clock_graphics_mhz") if nv else None,
                    adl.get("clock_graphics_mhz") if adl else None,
                ) if x is not None),
                None,
            )
            clk_mem = next(
                (x for x in (
                    nv.get("clock_memory_mhz") if nv else None,
                    adl.get("clock_memory_mhz") if adl else None,
                ) if x is not None),
                None,
            )

            sources = []
            if nv:
                sources.append(nv.get("source", "NVML"))
            if adl:
                sources.append("AMD ADL")
            sources.extend(["DXGI", "Windows PDH"])

            cuda_active = bool(torch_dev is not None)
            compute_role = (
                f"PyTorch CUDA:{torch_dev['cuda_index']} Active"
                if cuda_active
                else ("Dedicated dGPU (Host Driver Ready)" if gpu_type == "dedicated" else "Integrated iGPU (APU Shared Memory)")
            )
            vram_used_gb = round(float(vram_used_mb or 0.0) / 1024.0, 2)
            vram_total_gb = round(max(float(vram_total_mb or 0.0), 1.0) / 1024.0, 2)

            unified_gpus.append({
                "id": f"gpu-{idx}",
                "index": idx,
                "name": name,
                "vendor": ad["vendor"],
                "gpu_type": gpu_type,
                "status": "active" if utilization_pct >= 12 or cuda_active else "standby",
                "luid": luid,
                "pci_bus_id": (nv.get("pci_bus_id") if nv else None) or (adl.get("pci_bus_id") if adl else None) or wmi_meta.get("pnp_device_id"),
                "device_id": ad["device_id"],
                "driver_version": (nv.get("driver_version") if nv else None) or wmi_meta.get("driver_version") or None,
                "pstate": nv.get("pstate") if nv else None,
                "utilization_pct": utilization_pct,
                "memory_util_pct": nv.get("memory_util_pct") if nv else round((float(vram_used_mb) / max(1.0, float(vram_total_mb))) * 100),
                "vram_used_mb": round(float(vram_used_mb), 1),
                "vram_total_mb": round(float(vram_total_mb), 1),
                "vram_used_gb": vram_used_gb,
                "vram_total_gb": vram_total_gb,
                "shared_used_mb": round(float(shared_used_mb), 1),
                "shared_total_mb": round(float(shared_total_mb), 1),
                "temperature_c": round(float(temp_c), 1) if temp_c is not None else None,
                "power_draw_w": round(float(power_draw_w), 1) if power_draw_w is not None else None,
                "power_limit_w": round(float(power_limit_w), 1) if power_limit_w is not None else None,
                "fan_speed_pct": fan_speed_pct,
                "fan_rpm": fan_rpm,
                "fan_label": fan_label,
                "clock_graphics_mhz": clk_gfx,
                "clock_max_graphics_mhz": round(nv["clock_max_graphics_mhz"]) if nv and nv.get("clock_max_graphics_mhz") else None,
                "clock_memory_mhz": clk_mem,
                "clock_max_memory_mhz": round(nv["clock_max_memory_mhz"]) if nv and nv.get("clock_max_memory_mhz") else None,
                "clock_soc_mhz": adl.get("clock_soc_mhz") if adl else None,
                "active_engines": engines,
                "pytorch_cuda_active": cuda_active,
                "compute_role": compute_role,
                "telemetry_source": " + ".join(dict.fromkeys(sources)),
            })

    elif platform.system() == "Linux":
        # Merge Linux NVML GPUs + kernel sysfs DRM/PCI GPUs (covers Dedicated NVIDIA + AMD/Intel Integrated!)
        drm_gpus = _query_linux_drm_gpus()
        nv_by_slot = {str(g.get("pci_bus_id") or "").lower(): g for g in nv_gpus if g.get("pci_bus_id")}
        matched_nv: set[int] = set()

        for d in drm_gpus:
            slot = str(d.get("pci_bus_id") or "").lower()
            nv = nv_by_slot.get(slot)
            if not nv and d["vendor_id"] == 0x10DE:
                for g in nv_gpus:
                    if g["index"] not in matched_nv:
                        nv = g
                        break
            if nv:
                matched_nv.add(nv["index"])

            name = (nv["name"] if nv else None) or d["name"]
            gpu_type = nv["gpu_type"] if nv else d["gpu_type"]
            vram_used_mb = float((nv.get("vram_used_mb") if nv else None) if (nv and nv.get("vram_used_mb") is not None) else d.get("vram_used_mb", 0.0))
            vram_total_mb = float((nv.get("vram_total_mb") if nv else None) if (nv and nv.get("vram_total_mb") is not None) else d.get("vram_total_mb", 0.0))
            util_pct = int((nv.get("utilization_pct") if nv else None) if (nv and nv.get("utilization_pct") is not None) else d.get("utilization_pct", 0))
            temp_c = next((x for x in (nv.get("temperature_c") if nv else None, d.get("temperature_c"), pdh_data.get("acpi_temp_c")) if x is not None), None)
            pwr_w = next((x for x in (nv.get("power_draw_w") if nv else None, d.get("power_draw_w")) if x is not None), None)
            plim_w = next((x for x in (nv.get("power_limit_w") if nv else None, d.get("power_limit_w")) if x is not None), None)
            fan_pct = next((x for x in (nv.get("fan_speed_pct") if nv else None, d.get("fan_speed_pct")) if x is not None), None)
            fan_rpm = d.get("fan_rpm")
            fan_label = f"{fan_pct}%" if fan_pct is not None else (f"{fan_rpm} RPM" if fan_rpm is not None else ("APU/SoC Cooling" if gpu_type == "integrated" else "Driver Auto"))
            torch_dev = pt_info["cuda_devices"].get(name.lower())
            cuda_active = bool(torch_dev or (nv and pt_info["cuda_available"]))

            idx = len(unified_gpus)
            unified_gpus.append({
                "id": f"gpu-{idx}",
                "index": idx,
                "name": name,
                "vendor": d["vendor"],
                "gpu_type": gpu_type,
                "status": "active" if util_pct >= 12 or cuda_active else "standby",
                "luid": d.get("card"),
                "pci_bus_id": slot or (nv.get("pci_bus_id") if nv else None),
                "device_id": d.get("device_id"),
                "driver_version": (nv.get("driver_version") if nv else None) or d.get("driver_version"),
                "pstate": nv.get("pstate") if nv else None,
                "utilization_pct": util_pct,
                "memory_util_pct": nv.get("memory_util_pct") if nv else round((vram_used_mb / max(1.0, vram_total_mb)) * 100) if vram_total_mb > 0 else 0,
                "vram_used_mb": round(vram_used_mb, 1),
                "vram_total_mb": round(vram_total_mb, 1),
                "vram_used_gb": round(vram_used_mb / 1024.0, 2),
                "vram_total_gb": round(vram_total_mb / 1024.0, 2),
                "shared_used_mb": d.get("shared_used_mb", 0.0),
                "shared_total_mb": d.get("shared_total_mb", 0.0),
                "temperature_c": round(float(temp_c), 1) if temp_c is not None else None,
                "power_draw_w": round(float(pwr_w), 1) if pwr_w is not None else None,
                "power_limit_w": round(float(plim_w), 1) if plim_w is not None else None,
                "fan_speed_pct": fan_pct,
                "fan_rpm": fan_rpm,
                "fan_label": fan_label,
                "clock_graphics_mhz": (nv.get("clock_graphics_mhz") if nv else None) or d.get("clock_graphics_mhz"),
                "clock_max_graphics_mhz": (nv.get("clock_max_graphics_mhz") if nv else None) or d.get("clock_max_graphics_mhz"),
                "clock_memory_mhz": nv.get("clock_memory_mhz") if nv else None,
                "clock_max_memory_mhz": nv.get("clock_max_memory_mhz") if nv else None,
                "clock_soc_mhz": None,
                "active_engines": {},
                "pytorch_cuda_active": cuda_active,
                "compute_role": f"PyTorch CUDA Active" if cuda_active else ("Dedicated dGPU" if gpu_type == "dedicated" else "Integrated iGPU"),
                "telemetry_source": f"{nv['source']} + {d['source']}" if nv else d["source"],
            })

        # Any NVML GPU inside NVIDIA Docker / WSL where /sys/class/drm isn't mounted
        for nv in nv_gpus:
            if nv["index"] in matched_nv:
                continue
            vram_used_mb = float(nv.get("vram_used_mb") or 0.0)
            vram_total_mb = float(nv.get("vram_total_mb") or 0.0)
            fan_pct = nv.get("fan_speed_pct")
            idx = len(unified_gpus)
            cuda_active = bool(pt_info["cuda_available"])
            unified_gpus.append({
                "id": f"gpu-{idx}",
                "index": idx,
                "name": nv["name"],
                "vendor": "NVIDIA",
                "gpu_type": "dedicated",
                "status": "active" if (nv.get("utilization_pct") or 0) >= 12 or cuda_active else "standby",
                "luid": None,
                "pci_bus_id": nv.get("pci_bus_id"),
                "device_id": None,
                "driver_version": nv.get("driver_version"),
                "pstate": nv.get("pstate"),
                "utilization_pct": int(nv.get("utilization_pct") or 0),
                "memory_util_pct": int(nv.get("memory_util_pct") or 0),
                "vram_used_mb": round(vram_used_mb, 1),
                "vram_total_mb": round(vram_total_mb, 1),
                "vram_used_gb": round(vram_used_mb / 1024.0, 2),
                "vram_total_gb": round(vram_total_mb / 1024.0, 2),
                "shared_used_mb": 0.0,
                "shared_total_mb": 0.0,
                "temperature_c": nv.get("temperature_c"),
                "power_draw_w": nv.get("power_draw_w"),
                "power_limit_w": nv.get("power_limit_w"),
                "fan_speed_pct": fan_pct,
                "fan_rpm": None,
                "fan_label": f"{fan_pct}%" if fan_pct is not None else "Driver Auto",
                "clock_graphics_mhz": nv.get("clock_graphics_mhz"),
                "clock_max_graphics_mhz": round(nv["clock_max_graphics_mhz"]) if nv.get("clock_max_graphics_mhz") else None,
                "clock_memory_mhz": nv.get("clock_memory_mhz"),
                "clock_max_memory_mhz": round(nv["clock_max_memory_mhz"]) if nv.get("clock_max_memory_mhz") else None,
                "clock_soc_mhz": None,
                "active_engines": {},
                "pytorch_cuda_active": cuda_active,
                "compute_role": "PyTorch CUDA Active" if cuda_active else "Dedicated dGPU (Container/Host Driver)",
                "telemetry_source": nv.get("source", "NVML"),
            })

    elif platform.system() == "Darwin" and _CACHED_MAC_GPUS:
        for idx, mac_g in enumerate(_CACHED_MAC_GPUS):
            name = str(mac_g.get("sppci_model") or mac_g.get("_name") or "Apple GPU")
            cores_raw = mac_g.get("sppci_cores")
            bus = str(mac_g.get("sppci_bus") or "")
            is_builtin = "built-in" in bus.lower() or "apple" in name.lower()
            unified_gpus.append({
                "id": f"gpu-{idx}",
                "index": idx,
                "name": f"{name} ({cores_raw} cores)" if cores_raw else name,
                "vendor": "Apple" if "apple" in name.lower() else str(mac_g.get("spdisplays_vendor") or "Apple/AMD"),
                "gpu_type": "integrated" if is_builtin else "dedicated",
                "status": "active" if pt_info.get("mps_available") else "standby",
                "luid": None,
                "pci_bus_id": bus or None,
                "device_id": mac_g.get("spdisplays_device-id"),
                "driver_version": mac_g.get("spdisplays_mtlversion") or "Metal",
                "pstate": None,
                "utilization_pct": 0,
                "memory_util_pct": 0,
                "vram_used_mb": 0.0,
                "vram_total_mb": 0.0,
                "vram_used_gb": 0.0,
                "vram_total_gb": 0.0,
                "shared_used_mb": 0.0,
                "shared_total_mb": 0.0,
                "temperature_c": None,
                "power_draw_w": None,
                "power_limit_w": None,
                "fan_speed_pct": None,
                "fan_rpm": None,
                "fan_label": "macOS SMC Managed",
                "clock_graphics_mhz": None,
                "clock_max_graphics_mhz": None,
                "clock_memory_mhz": None,
                "clock_max_memory_mhz": None,
                "clock_soc_mhz": None,
                "active_engines": {},
                "pytorch_cuda_active": bool(pt_info.get("mps_available")),
                "compute_role": "PyTorch MPS (Metal)" if pt_info.get("mps_available") else "Unified Metal GPU",
                "telemetry_source": "macOS system_profiler",
            })

    # Sort Dedicated dGPUs before Integrated iGPUs and assign clean sequential IDs
    unified_gpus.sort(key=lambda g: (0 if g["gpu_type"] == "dedicated" else 1, g["index"]))
    for pos, g in enumerate(unified_gpus):
        g["id"] = f"gpu-{pos}"

    if unified_gpus:
        probe_note = (
            f"Live hardware probes detected {len(unified_gpus)} physical GPU(s) on {env_info['label']}."
        )
    elif env_info["containerized"]:
        probe_note = (
            f"{env_info['label']} CPU-only runtime: no PCIe GPU (/dev/nvidia* or /sys/class/drm) is passed into this container; GeoSRNet runs on container vCPUs."
        )
    else:
        probe_note = (
            f"No dedicated or integrated GPU exposed by OS drivers on {env_info['label']}; running in CPU inference mode."
        )

    with _LOCK:
        for g in unified_gpus:
            dq = _PER_GPU_TREND.setdefault(g["id"], collections.deque(maxlen=24))
            dq.append(int(g["utilization_pct"]))
            hist = list(dq)
            while len(hist) < 12:
                hist.insert(0, hist[0])
            g["trend"] = [{"t": str(i), "v": v} for i, v in enumerate(hist)]

        agg_util = max(g["utilization_pct"] for g in unified_gpus) if unified_gpus else 0
        _AGG_GPU_TREND.append(agg_util)
        agg_hist = list(_AGG_GPU_TREND)
        while len(agg_hist) < 24:
            agg_hist.insert(0, agg_hist[0])

        snap = {
            "gpus": unified_gpus,
            "gpu_count": len(unified_gpus),
            "dedicated_count": sum(1 for g in unified_gpus if g["gpu_type"] == "dedicated"),
            "integrated_count": sum(1 for g in unified_gpus if g["gpu_type"] == "integrated"),
            "total_vram_gb": round(sum(float(g["vram_total_gb"]) for g in unified_gpus), 2),
            "used_vram_gb": round(sum(float(g["vram_used_gb"]) for g in unified_gpus), 2),
            "aggregate_util_pct": agg_util,
            "trend": [{"t": str(i), "v": v} for i, v in enumerate(agg_hist)],
            "torch_version": pt_info["torch_version"],
            "cuda_available": pt_info["cuda_available"],
            "mps_available": pt_info.get("mps_available", False),
            "acpi_temp_c": pdh_data.get("acpi_temp_c"),
            "hostname": platform.node(),
            "os_label": f"{platform.system()} {platform.release()}",
            "environment": env_info,
            "probe_sources": probe_sources,
            "probe_note": probe_note,
        }
        _LAST_SNAPSHOT = snap
        _LAST_SNAPSHOT_TS = time.monotonic()
        return snap


if __name__ == "__main__":
    print(json.dumps(collect_gpu_telemetry(force_refresh=True), indent=2))
