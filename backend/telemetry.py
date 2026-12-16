import ctypes
from ctypes import wintypes
from collections import defaultdict, deque
from datetime import datetime, timezone
import os
import platform
import socket
import subprocess
import threading
import time
from typing import Optional

import psutil

from .config import PROTECTED_SYSTEM_PROCESSES
from .db import get_whitelist
from .models import (
    CpuTelemetry,
    DiskTelemetry,
    FlightRecorderPoint,
    GpuProcessVram,
    GpuTelemetry,
    MemoryTelemetry,
    NetworkTelemetry,
    ProcessGroup,
    TelemetrySnapshot,
)


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


class PERFORMANCE_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("CommitTotal", ctypes.c_size_t),
        ("CommitLimit", ctypes.c_size_t),
        ("CommitPeak", ctypes.c_size_t),
        ("PhysicalTotal", ctypes.c_size_t),
        ("PhysicalAvailable", ctypes.c_size_t),
        ("SystemCache", ctypes.c_size_t),
        ("KernelTotal", ctypes.c_size_t),
        ("KernelPaged", ctypes.c_size_t),
        ("KernelNonpaged", ctypes.c_size_t),
        ("PageSize", ctypes.c_size_t),
        ("HandleCount", wintypes.DWORD),
        ("ProcessCount", wintypes.DWORD),
        ("ThreadCount", wintypes.DWORD),
    ]


def is_user_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _get_cpu_brand_name() -> str:
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
        ) as key:
            name, _ = winreg.QueryValueEx(key, "ProcessorNameString")
            return " ".join(str(name).split())
    except Exception:
        return platform.processor() or "Windows x64 Processor"


def _read_standby_and_modified_mb() -> tuple[float, float]:
    """Read real Standby Cache & Modified Page List bytes via Windows performance counters."""
    try:
        ps_cmd = (
            "(Get-Counter '\\Memory\\Standby Cache Normal Priority Bytes',"
            "'\\Memory\\Standby Cache Reserve Bytes',"
            "'\\Memory\\Standby Cache Core Bytes',"
            "'\\Memory\\Modified Page List Bytes' -ErrorAction SilentlyContinue).CounterSamples "
            "| Select-Object Path, CookedValue | ConvertTo-Json -Compress"
        )
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode != 0 or not res.stdout.strip():
            return 0.0, 0.0
        import json

        data = json.loads(res.stdout)
        if isinstance(data, dict):
            data = [data]
        standby_bytes = 0.0
        modified_bytes = 0.0
        for sample in data:
            p = str(sample.get("Path", "")).lower()
            v = float(sample.get("CookedValue", 0.0) or 0.0)
            if "standby cache" in p:
                standby_bytes += v
            elif "modified page list" in p:
                modified_bytes += v
        return round(standby_bytes / (1024 ** 2), 1), round(modified_bytes / (1024 ** 2), 1)
    except Exception:
        return 0.0, 0.0


def _read_windows_gpu_process_vram() -> list[GpuProcessVram]:
    """Read accurate per-process Dedicated VRAM usage on Windows WDDM via PDH counters."""
    try:
        ps_cmd = (
            "(Get-Counter '\\GPU Process Memory(*)\\Dedicated Usage' -ErrorAction SilentlyContinue).CounterSamples "
            "| Where-Object { $_.CookedValue -gt 4194304 } "
            "| Select-Object InstanceName, CookedValue | ConvertTo-Json -Compress"
        )
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode != 0 or not res.stdout.strip():
            return []
        import json
        import re

        data = json.loads(res.stdout)
        if isinstance(data, dict):
            data = [data]

        pid_totals: dict[int, float] = defaultdict(float)
        for sample in data:
            inst = str(sample.get("InstanceName", ""))
            m = re.search(r"pid_(\d+)_", inst)
            if not m:
                continue
            pid = int(m.group(1))
            mb = float(sample.get("CookedValue", 0.0) or 0.0) / (1024 ** 2)
            pid_totals[pid] += mb

        procs: list[GpuProcessVram] = []
        for pid, mb in pid_totals.items():
            try:
                pname = psutil.Process(pid).name()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pname = f"pid_{pid}"
            procs.append(
                GpuProcessVram(
                    pid=pid,
                    name=pname,
                    vram_mb=round(mb, 1),
                    gpu_type="WDDM",
                )
            )
        procs.sort(key=lambda p: p.vram_mb, reverse=True)
        return procs
    except Exception:
        return []


def _read_windows_wddm_gpus() -> list[GpuTelemetry]:
    """Multi-vendor Windows GPU fallback (AMD / Intel / Microsoft WDDM) via WMI + PDH counters."""
    try:
        ps_cmd = (
            "$vc = Get-CimInstance Win32_VideoController | Where-Object { $_.Name -notlike '*Basic*' } | Select-Object -First 2 Name, AdapterRAM, DriverVersion; "
            "$util = (Get-Counter '\\GPU Engine(*)\\Utilization Percentage' -ErrorAction SilentlyContinue).CounterSamples | Measure-Object -Property CookedValue -Maximum; "
            "$vram = (Get-Counter '\\GPU Adapter Memory(*)\\Dedicated Usage' -ErrorAction SilentlyContinue).CounterSamples | Measure-Object -Property CookedValue -Sum; "
            "[PSCustomObject]@{ controllers = @($vc); util = [double]($util.Maximum); vram_bytes = [double]($vram.Sum) } | ConvertTo-Json -Depth 3 -Compress"
        )
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode != 0 or not res.stdout.strip():
            return []
        import json

        payload = json.loads(res.stdout)
        ctrls = payload.get("controllers") or []
        if isinstance(ctrls, dict):
            ctrls = [ctrls]
        if not ctrls:
            return []
        util_pct = min(100.0, round(float(payload.get("util") or 0.0), 1))
        vram_used_mb = round(float(payload.get("vram_bytes") or 0.0) / (1024 ** 2), 1)
        procs = _read_windows_gpu_process_vram()
        gpus: list[GpuTelemetry] = []
        for idx, c in enumerate(ctrls):
            name = str(c.get("Name") or f"Windows GPU {idx}")
            total_bytes = float(c.get("AdapterRAM") or 0.0)
            # Win32_VideoController AdapterRAM caps at 4GB uint32; fallback to max(used, total)
            total_mb = round(max(total_bytes / (1024 ** 2), vram_used_mb, 512.0), 1)
            gpus.append(
                GpuTelemetry(
                    index=idx,
                    name=name,
                    utilization_percent=util_pct if idx == 0 else 0.0,
                    vram_used_mb=vram_used_mb if idx == 0 else 0.0,
                    vram_total_mb=total_mb,
                    vram_percent=round(min(100.0, (vram_used_mb / total_mb) * 100.0), 1) if idx == 0 else 0.0,
                    driver_version=str(c.get("DriverVersion") or "") or None,
                    processes=procs if idx == 0 else [],
                )
            )
        return gpus
    except Exception:
        return []


def _read_all_gpus() -> list[GpuTelemetry]:
    nv = _read_nvidia_gpus()
    if nv:
        return nv
    return _read_windows_wddm_gpus()


def _get_foreground_pid() -> Optional[int]:
    try:
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = wintypes.DWORD(0)
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value) if pid.value > 4 else None
    except Exception:
        return None


def _read_nvidia_gpus() -> list[GpuTelemetry]:
    try:
        gpu_res = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=index,name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,fan.speed,driver_version",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=2.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if gpu_res.returncode != 0 or not gpu_res.stdout.strip():
            return []

        pmon_map: dict[int, list[GpuProcessVram]] = defaultdict(list)
        pmon_res = subprocess.run(
            ["nvidia-smi", "pmon", "-c", "1", "-s", "m"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=2.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if pmon_res.returncode == 0:
            for line in pmon_res.stdout.splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                parts = stripped.split()
                # Format: gpu pid type fb ccpm command
                if len(parts) >= 6:
                    try:
                        gpu_idx = int(parts[0])
                        pid = int(parts[1])
                        ptype = parts[2]
                        fb_mb = 0.0 if parts[3] == "-" else float(parts[3])
                        cmd_name = parts[-1]
                        if pid > 0 and fb_mb > 0:
                            pmon_map[gpu_idx].append(
                                GpuProcessVram(
                                    pid=pid,
                                    name=cmd_name,
                                    vram_mb=round(fb_mb, 1),
                                    gpu_type=ptype,
                                )
                            )
                    except ValueError:
                        continue

        def _opt_float(val: str) -> Optional[float]:
            v = val.strip()
            if not v or v in {"[N/A]", "N/A", "[Not Supported]", "-"}:
                return None
            try:
                return float(v)
            except ValueError:
                return None

        wddm_procs: list[GpuProcessVram] | None = None
        gpus: list[GpuTelemetry] = []
        for line in gpu_res.stdout.strip().splitlines():
            cols = [c.strip() for c in line.split(",")]
            if len(cols) < 9:
                continue
            idx = int(cols[0])
            used_mb = _opt_float(cols[3]) or 0.0
            total_mb = _opt_float(cols[4]) or 1.0
            procs = sorted(pmon_map.get(idx, []), key=lambda p: p.vram_mb, reverse=True)
            if not procs and idx == 0:
                if wddm_procs is None:
                    wddm_procs = _read_windows_gpu_process_vram()
                procs = wddm_procs
            gpus.append(
                GpuTelemetry(
                    index=idx,
                    name=cols[1],
                    utilization_percent=round(_opt_float(cols[2]) or 0.0, 1),
                    vram_used_mb=round(used_mb, 1),
                    vram_total_mb=round(total_mb, 1),
                    vram_percent=round((used_mb / total_mb) * 100.0, 1),
                    temperature_c=_opt_float(cols[5]),
                    power_draw_w=_opt_float(cols[6]),
                    fan_percent=_opt_float(cols[7]),
                    driver_version=cols[8] if cols[8] else None,
                    processes=procs,
                )
            )
        return gpus
    except Exception:
        return []


def _read_windows_wddm_gpus() -> list[GpuTelemetry]:
    """Multi-vendor Windows GPU fallback (AMD / Intel / Microsoft WDDM) via WMI + PDH counters."""
    try:
        ps_cmd = (
            "$vc = Get-CimInstance Win32_VideoController | Where-Object { $_.Name -notlike '*Basic*' } | Select-Object -First 2 Name, AdapterRAM, DriverVersion; "
            "$util = (Get-Counter '\\GPU Engine(*)\\Utilization Percentage' -ErrorAction SilentlyContinue).CounterSamples | Measure-Object -Property CookedValue -Maximum; "
            "$vram = (Get-Counter '\\GPU Adapter Memory(*)\\Dedicated Usage' -ErrorAction SilentlyContinue).CounterSamples | Measure-Object -Property CookedValue -Sum; "
            "[PSCustomObject]@{ controllers = @($vc); util = [double]($util.Maximum); vram_bytes = [double]($vram.Sum) } | ConvertTo-Json -Depth 3 -Compress"
        )
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode != 0 or not res.stdout.strip():
            return []
        import json

        payload = json.loads(res.stdout)
        ctrls = payload.get("controllers") or []
        if isinstance(ctrls, dict):
            ctrls = [ctrls]
        if not ctrls:
            return []
        util_pct = min(100.0, round(float(payload.get("util") or 0.0), 1))
        vram_used_mb = round(float(payload.get("vram_bytes") or 0.0) / (1024 ** 2), 1)
        procs = _read_windows_gpu_process_vram()
        gpus: list[GpuTelemetry] = []
        for idx, c in enumerate(ctrls):
            name = str(c.get("Name") or f"Windows GPU {idx}")
            total_bytes = float(c.get("AdapterRAM") or 0.0)
            # Win32_VideoController AdapterRAM caps at 4GB uint32; fallback to max(used, total)
            total_mb = round(max(total_bytes / (1024 ** 2), vram_used_mb, 512.0), 1)
            gpus.append(
                GpuTelemetry(
                    index=idx,
                    name=name,
                    utilization_percent=util_pct if idx == 0 else 0.0,
                    vram_used_mb=vram_used_mb if idx == 0 else 0.0,
                    vram_total_mb=total_mb,
                    vram_percent=round(min(100.0, (vram_used_mb / total_mb) * 100.0), 1) if idx == 0 else 0.0,
                    driver_version=str(c.get("DriverVersion") or "") or None,
                    processes=procs if idx == 0 else [],
                )
            )
        return gpus
    except Exception:
        return []


def _read_all_gpus() -> list[GpuTelemetry]:
    nv = _read_nvidia_gpus()
    if nv:
        return nv
    return _read_windows_wddm_gpus()


def _get_foreground_pid() -> Optional[int]:
    try:
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = wintypes.DWORD(0)
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value) if pid.value > 4 else None
    except Exception:
        return None


def _categorize_process(name_lower: str) -> str:
    if name_lower in PROTECTED_SYSTEM_PROCESSES:
        return "system"
    if any(b in name_lower for b in ("chrome", "msedge", "firefox", "brave", "opera", "arc")):
        return "browser"
    if any(d in name_lower for d in ("code", "cursor", "python", "node", "docker", "wt", "powershell", "pwsh", "ollama")):
        return "dev"
    if any(m in name_lower for m in ("discord", "slack", "teams", "spotify", "onedrive", "steam", "epic")):
        return "background"
    return "user"


class TelemetryCollector:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ring: deque[FlightRecorderPoint] = deque(maxlen=900)
        self._latest: Optional[TelemetrySnapshot] = None
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._cpu_name = _get_cpu_brand_name()
        self._hostname = socket.gethostname()
        self._os_version = f"Windows {platform.release()} ({platform.version()})"
        self._cached_gpus: list[GpuTelemetry] = []
        self._cached_standby_mb = 0.0
        self._cached_modified_mb = 0.0
        self._slow_poll_tick = 0
        self._prev_net = psutil.net_io_counters()
        self._prev_disk = psutil.disk_io_counters()
        self._prev_ctx = psutil.cpu_stats().ctx_switches
        self._prev_time = time.monotonic()
        # Prime cpu_percent counters once so first real sample is non-zero accurate
        psutil.cpu_percent(interval=None, percpu=True)

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self.collect_once()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="voider-telemetry")
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def _loop(self) -> None:
        while self._running:
            start = time.monotonic()
            try:
                self.collect_once()
            except Exception:
                pass
            elapsed = time.monotonic() - start
            sleep_for = max(0.2, 1.0 - elapsed)
            time.sleep(sleep_for)

    def collect_once(self) -> TelemetrySnapshot:
        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()
        now_epoch = time.time()
        mono = time.monotonic()
        dt = max(0.25, mono - self._prev_time)

        # Refresh heavier external probes every 3 seconds (GPU + Windows Standby Counter)
        if self._slow_poll_tick % 3 == 0:
            self._cached_gpus = _read_all_gpus()
            sb_mb, mod_mb = _read_standby_and_modified_mb()
            if sb_mb > 0 or self._slow_poll_tick == 0:
                self._cached_standby_mb = sb_mb
                self._cached_modified_mb = mod_mb
        self._slow_poll_tick += 1

        # CPU
        per_core = [round(v, 1) for v in psutil.cpu_percent(interval=None, percpu=True)]
        cpu_total = round(sum(per_core) / len(per_core), 1) if per_core else round(psutil.cpu_percent(), 1)
        freq = psutil.cpu_freq()
        cpu_stats = psutil.cpu_stats()
        ctx_delta = max(0, cpu_stats.ctx_switches - self._prev_ctx)
        self._prev_ctx = cpu_stats.ctx_switches

        cpu_model = CpuTelemetry(
            name=self._cpu_name,
            usage_percent=cpu_total,
            per_core=per_core,
            cores_physical=psutil.cpu_count(logical=False) or 1,
            cores_logical=psutil.cpu_count(logical=True) or 1,
            freq_current_mhz=round(freq.current, 0) if freq else 0.0,
            freq_max_mhz=round(freq.max, 0) if freq else 0.0,
            context_switches_per_sec=round(ctx_delta / dt, 0),
        )

        # RAM & Commit Charge via Win32 GlobalMemoryStatusEx + GetPerformanceInfo
        mem_status = MEMORYSTATUSEX()
        mem_status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem_status))

        perf_info = PERFORMANCE_INFORMATION()
        perf_info.cb = ctypes.sizeof(PERFORMANCE_INFORMATION)
        ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(perf_info), perf_info.cb)
        page_size = perf_info.PageSize or 4096

        vm = psutil.virtual_memory()
        total_gb = vm.total / (1024 ** 3)
        avail_gb = vm.available / (1024 ** 3)
        used_gb = (vm.total - vm.available) / (1024 ** 3)

        commit_used_gb = (perf_info.CommitTotal * page_size) / (1024 ** 3)
        commit_limit_gb = max(0.1, (perf_info.CommitLimit * page_size) / (1024 ** 3))
        kernel_gb = (perf_info.KernelTotal * page_size) / (1024 ** 3)

        # Fallback estimate for standby if Get-Counter returned 0
        sys_cache_gb = (perf_info.SystemCache * page_size) / (1024 ** 3)
        standby_gb = self._cached_standby_mb / 1024.0 if self._cached_standby_mb > 0 else max(0.0, sys_cache_gb * 0.65)
        modified_gb = self._cached_modified_mb / 1024.0
        active_private_gb = max(0.1, used_gb - kernel_gb)

        pf_total_gb = max(0.0, (mem_status.ullTotalPageFile - mem_status.ullTotalPhys) / (1024 ** 3))
        pf_avail_gb = max(0.0, (mem_status.ullAvailPageFile - mem_status.ullAvailPhys) / (1024 ** 3))

        memory_model = MemoryTelemetry(
            total_gb=round(total_gb, 2),
            used_gb=round(used_gb, 2),
            available_gb=round(avail_gb, 2),
            usage_percent=round(vm.percent, 1),
            active_private_gb=round(active_private_gb, 2),
            standby_gb=round(standby_gb, 2),
            modified_gb=round(modified_gb, 2),
            kernel_gb=round(kernel_gb, 2),
            commit_used_gb=round(commit_used_gb, 2),
            commit_limit_gb=round(commit_limit_gb, 2),
            commit_percent=round((commit_used_gb / commit_limit_gb) * 100.0, 1),
            pagefile_used_gb=round(max(0.0, pf_total_gb - pf_avail_gb), 2),
            pagefile_total_gb=round(pf_total_gb, 2),
        )

        # Disks & I/O rates
        disks: list[DiskTelemetry] = []
        for part in psutil.disk_partitions(all=False):
            if "cdrom" in part.opts.lower() or not part.fstype:
                continue
            try:
                usage = psutil.disk_usage(part.mountpoint)
                disks.append(
                    DiskTelemetry(
                        device=part.device,
                        mountpoint=part.mountpoint,
                        fstype=part.fstype,
                        total_gb=round(usage.total / (1024 ** 3), 1),
                        used_gb=round(usage.used / (1024 ** 3), 1),
                        free_gb=round(usage.free / (1024 ** 3), 1),
                        used_percent=round(usage.percent, 1),
                    )
                )
            except PermissionError:
                continue

        cur_disk = psutil.disk_io_counters()
        disk_read_mbps = 0.0
        disk_write_mbps = 0.0
        if cur_disk and self._prev_disk:
            disk_read_mbps = round(max(0, cur_disk.read_bytes - self._prev_disk.read_bytes) / dt / (1024 ** 2), 2)
            disk_write_mbps = round(max(0, cur_disk.write_bytes - self._prev_disk.write_bytes) / dt / (1024 ** 2), 2)
        self._prev_disk = cur_disk

        # Network
        cur_net = psutil.net_io_counters()
        up_kbps = 0.0
        down_kbps = 0.0
        if cur_net and self._prev_net:
            up_kbps = round(max(0, cur_net.bytes_sent - self._prev_net.bytes_sent) / dt / 1024.0, 1)
            down_kbps = round(max(0, cur_net.bytes_recv - self._prev_net.bytes_recv) / dt / 1024.0, 1)
        self._prev_net = cur_net
        self._prev_time = mono

        net_model = NetworkTelemetry(
            upload_kbps=up_kbps,
            download_kbps=down_kbps,
            total_sent_gb=round((cur_net.bytes_sent if cur_net else 0) / (1024 ** 3), 2),
            total_recv_gb=round((cur_net.bytes_recv if cur_net else 0) / (1024 ** 3), 2),
        )

        # Map GPU VRAM by PID
        pid_vram: dict[int, float] = {}
        for g in self._cached_gpus:
            for gp in g.processes:
                pid_vram[gp.pid] = pid_vram.get(gp.pid, 0.0) + gp.vram_mb

        # Grouped Process Tree with Foreground & Disk I/O Intelligence
        whitelist = set(get_whitelist())
        fg_pid = _get_foreground_pid()
        if not hasattr(self, "_prev_proc_io"):
            self._prev_proc_io: dict[int, tuple[int, int]] = {}
        next_proc_io: dict[int, tuple[int, int]] = {}

        grouped: dict[str, dict] = {}
        logical_cores = max(1, cpu_model.cores_logical)
        for proc in psutil.process_iter(["pid", "ppid", "name", "cpu_percent", "memory_info", "exe", "io_counters"]):
            try:
                info = proc.info
                pid = info["pid"]
                if pid == 0:
                    continue
                pname = info["name"] or f"pid_{pid}"
                key = pname.lower()
                mem = info["memory_info"]
                rss_mb = (mem.rss / (1024 ** 2)) if mem else 0.0
                priv_mb = (getattr(mem, "private", mem.rss) / (1024 ** 2)) if mem else 0.0
                cpu_p = (info["cpu_percent"] or 0.0) / logical_cores
                vram_mb = pid_vram.get(pid, 0.0)

                r_kbps = 0.0
                w_kbps = 0.0
                io = info.get("io_counters")
                if io:
                    next_proc_io[pid] = (io.read_bytes, io.write_bytes)
                    prev_io = self._prev_proc_io.get(pid)
                    if prev_io:
                        r_kbps = max(0.0, (io.read_bytes - prev_io[0]) / dt / 1024.0)
                        w_kbps = max(0.0, (io.write_bytes - prev_io[1]) / dt / 1024.0)

                if key not in grouped:
                    grouped[key] = {
                        "name": pname,
                        "pids": [],
                        "ppid": info.get("ppid"),
                        "exe_path": info.get("exe") or "",
                        "is_foreground": False,
                        "cpu": 0.0,
                        "ram": 0.0,
                        "priv": 0.0,
                        "vram": 0.0,
                        "disk_r": 0.0,
                        "disk_w": 0.0,
                    }
                grouped[key]["pids"].append(pid)
                if fg_pid and pid == fg_pid:
                    grouped[key]["is_foreground"] = True
                if not grouped[key]["exe_path"] and info.get("exe"):
                    grouped[key]["exe_path"] = info["exe"]
                grouped[key]["cpu"] += cpu_p
                grouped[key]["ram"] += rss_mb
                grouped[key]["priv"] += priv_mb
                grouped[key]["vram"] += vram_mb
                grouped[key]["disk_r"] += r_kbps
                grouped[key]["disk_w"] += w_kbps
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        self._prev_proc_io = next_proc_io

        process_groups: list[ProcessGroup] = []
        for key, item in grouped.items():
            is_prot = key in PROTECTED_SYSTEM_PROCESSES or os.getpid() in item["pids"]
            is_fg = bool(item["is_foreground"])
            is_active = is_fg or item["cpu"] >= 2.0 or (item["disk_r"] + item["disk_w"]) >= 512.0
            role = "system_critical" if is_prot else ("active" if is_active else "background")
            process_groups.append(
                ProcessGroup(
                    name=item["name"],
                    process_count=len(item["pids"]),
                    pids=item["pids"],
                    cpu_percent=round(item["cpu"], 1),
                    ram_mb=round(item["ram"], 1),
                    private_mb=round(item["priv"], 1),
                    vram_mb=round(item["vram"], 1),
                    is_protected=is_prot,
                    is_whitelisted=key in whitelist,
                    category=_categorize_process(key),
                    ppid=item["ppid"],
                    exe_path=item["exe_path"],
                    is_foreground=is_fg,
                    disk_read_kbps=round(item["disk_r"], 1),
                    disk_write_kbps=round(item["disk_w"], 1),
                    role=role,  # type: ignore[arg-type]
                )
            )
        process_groups.sort(key=lambda g: (g.ram_mb + g.vram_mb * 1.5, g.cpu_percent), reverse=True)

        top_cpu = max(process_groups, key=lambda p: p.cpu_percent, default=None)
        top_ram = max(process_groups, key=lambda p: p.ram_mb, default=None)
        primary_gpu = self._cached_gpus[0] if self._cached_gpus else None

        uptime_hours = round((time.time() - psutil.boot_time()) / 3600.0, 1)
        snapshot = TelemetrySnapshot(
            timestamp=now_iso,
            epoch=now_epoch,
            hostname=self._hostname,
            os_version=self._os_version,
            uptime_hours=uptime_hours,
            is_admin=is_user_admin(),
            cpu=cpu_model,
            memory=memory_model,
            gpus=self._cached_gpus,
            disks=disks,
            disk_read_mbps=disk_read_mbps,
            disk_write_mbps=disk_write_mbps,
            network=net_model,
            top_processes=process_groups[:45],
        )

        ring_point = FlightRecorderPoint(
            timestamp=now_iso,
            epoch=now_epoch,
            cpu_percent=cpu_model.usage_percent,
            ram_percent=memory_model.usage_percent,
            commit_percent=memory_model.commit_percent,
            gpu_percent=primary_gpu.utilization_percent if primary_gpu else 0.0,
            vram_percent=primary_gpu.vram_percent if primary_gpu else 0.0,
            disk_io_mbps=round(disk_read_mbps + disk_write_mbps, 2),
            net_kbps=round(up_kbps + down_kbps, 1),
            top_cpu_process=top_cpu.name if top_cpu else "None",
            top_cpu_value=top_cpu.cpu_percent if top_cpu else 0.0,
            top_ram_process=top_ram.name if top_ram else "None",
            top_ram_mb=top_ram.ram_mb if top_ram else 0.0,
        )

        with self._lock:
            self._latest = snapshot
            self._ring.append(ring_point)

        return snapshot

    def get_latest(self) -> TelemetrySnapshot:
        with self._lock:
            if self._latest is not None:
                return self._latest
        return self.collect_once()

    def get_flight_recorder(self, minutes: int = 15) -> list[FlightRecorderPoint]:
        limit = max(10, min(900, minutes * 60))
        with self._lock:
            pts = list(self._ring)
        return pts[-limit:]


collector = TelemetryCollector()
