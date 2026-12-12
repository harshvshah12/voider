import ctypes
from ctypes import wintypes
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import winreg
from typing import Any
import uuid

import psutil

from .config import MODE_PROFILES, PROTECTED_SYSTEM_PROCESSES
from .db import get_rollback, get_whitelist, mark_rollback_undone, record_rollback
from .elevated_standby import purge_standby_list
from .models import CacheScanResponse, CacheTarget, DefenderStatusResponse, ExecutionResult
from .telemetry import collector, is_user_admin

import threading

_DEFENDER_LOCK = threading.Lock()
_DEFENDER_STATE: dict[str, Any] = {
    "running": False,
    "scan_type": None,
    "last_result": None,
    "started_at": None,
}


PROCESS_SET_INFORMATION = 0x0200
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_SET_QUOTA = 0x0100
PROCESS_POWER_THROTTLING_CURRENT_VERSION = 1
PROCESS_POWER_THROTTLING_EXECUTION_SPEED = 0x1
PROCESS_INFORMATION_POWER_THROTTLING = 4
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
NORMAL_PRIORITY_CLASS = 0x00000020


class PROCESS_POWER_THROTTLING_STATE(ctypes.Structure):
    _fields_ = [
        ("Version", wintypes.ULONG),
        ("ControlMask", wintypes.ULONG),
        ("StateMask", wintypes.ULONG),
    ]


def _scan_directory_size(path: Path, max_files: int = 8000) -> tuple[float, int]:
    if not path.exists() or not path.is_dir():
        return 0.0, 0
    total_bytes = 0
    file_count = 0
    stack = [path]
    while stack and file_count < max_files:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    if file_count >= max_files:
                        break
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_file(follow_symlinks=False):
                            total_bytes += entry.stat(follow_symlinks=False).st_size
                            file_count += 1
                        elif entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                    except (PermissionError, OSError):
                        continue
        except (PermissionError, OSError):
            continue
    return round(total_bytes / (1024 ** 2), 2), file_count


def _delete_directory_contents(path: Path) -> tuple[float, int]:
    if not path.exists() or not path.is_dir():
        return 0.0, 0
    freed_bytes = 0
    removed = 0
    try:
        with os.scandir(path) as it:
            entries = list(it)
    except (PermissionError, OSError):
        return 0.0, 0

    for entry in entries:
        ep = Path(entry.path)
        try:
            if entry.is_symlink():
                continue
            if entry.is_file(follow_symlinks=False):
                sz = entry.stat(follow_symlinks=False).st_size
                ep.unlink(missing_ok=True)
                freed_bytes += sz
                removed += 1
            elif entry.is_dir(follow_symlinks=False):
                sz_mb, count = _scan_directory_size(ep, max_files=4000)
                shutil.rmtree(ep, ignore_errors=True)
                if not ep.exists():
                    freed_bytes += int(sz_mb * (1024 ** 2))
                    removed += count
        except (PermissionError, OSError):
            continue
    return round(freed_bytes / (1024 ** 2), 2), removed


def scan_cleanable_caches() -> CacheScanResponse:
    local_app = Path(os.environ.get("LOCALAPPDATA", ""))
    user_temp = Path(os.environ.get("TEMP", ""))
    win_temp = Path(r"C:\Windows\Temp")
    win_wer = Path(r"C:\ProgramData\Microsoft\Windows\WER\ReportArchive")

    candidate_specs: list[tuple[str, int, str, str, Path, bool, str]] = [
        (
            "user_temp",
            1,
            "Tier 1 (Instant Safe)",
            "Windows User Temp",
            user_temp,
            True,
            "Temporary installer and application scratch files in %TEMP%.",
        ),
        (
            "windows_temp",
            1,
            "Tier 1 (Instant Safe)",
            "System Windows Temp",
            win_temp,
            True,
            "System temporary files (locked active files are skipped automatically).",
        ),
        (
            "wer_dumps",
            1,
            "Tier 1 (Instant Safe)",
            "Windows Crash & Error Reports",
            win_wer,
            True,
            "Archived Windows Error Reporting crash telemetry bundles.",
        ),
        (
            "chrome_cache",
            1,
            "Tier 1 (Instant Safe)",
            "Google Chrome Media & GPU Cache",
            local_app / "Google" / "Chrome" / "User Data" / "Default" / "Cache" / "Cache_Data",
            True,
            "Disposable web asset cache. Cookies, logins, and tabs stay untouched.",
        ),
        (
            "edge_cache",
            1,
            "Tier 1 (Instant Safe)",
            "Microsoft Edge Media Cache",
            local_app / "Microsoft" / "Edge" / "User Data" / "Default" / "Cache" / "Cache_Data",
            True,
            "Disposable Edge cache. Cookies, logins, and sessions remain intact.",
        ),
        (
            "brave_cache",
            1,
            "Tier 1 (Instant Safe)",
            "Brave Browser Media Cache",
            local_app / "BraveSoftware" / "Brave-Browser" / "User Data" / "Default" / "Cache" / "Cache_Data",
            True,
            "Disposable Brave web media cache. Bookmarks, wallets, cookies, and sessions remain intact.",
        ),
        (
            "dx_shader",
            2,
            "Tier 2 (Rebuildable)",
            "DirectX Shader Cache",
            local_app / "D3DSCache",
            True,
            "Compiled Direct3D shader binaries (rebuilt cleanly by games/apps on next launch).",
        ),
        (
            "nvidia_dxcache",
            2,
            "Tier 2 (Rebuildable)",
            "NVIDIA DXCache",
            local_app / "NVIDIA" / "DXCache",
            True,
            "Cached NVIDIA DirectX shaders. Safe to clear when troubleshooting stutter or low space.",
        ),
        (
            "nvidia_glcache",
            2,
            "Tier 2 (Rebuildable)",
            "NVIDIA GLCache",
            local_app / "NVIDIA" / "GLCache",
            True,
            "Cached OpenGL/Vulkan shader artifacts.",
        ),
        (
            "pip_cache",
            2,
            "Tier 2 (Rebuildable)",
            "Python pip Wheel Cache",
            local_app / "pip" / "Cache",
            True,
            "Downloaded Python wheel archives cached from past pip installs.",
        ),
        (
            "uv_cache",
            2,
            "Tier 2 (Rebuildable)",
            "uv Package Cache",
            local_app / "uv" / "cache",
            True,
            "Cached Python uv tool & wheel downloads.",
        ),
        (
            "npm_cache",
            2,
            "Tier 2 (Rebuildable)",
            "Node npm Cache",
            local_app / "npm-cache",
            True,
            "Local npm package tarball cache.",
        ),
    ]

    # Also check Downloads installers (>50 MB) as Tier 3 Review-only
    downloads = Path.home() / "Downloads"
    targets: list[CacheTarget] = []
    for cid, tier, tier_label, name, path, safe_auto, desc in candidate_specs:
        if not str(path):
            continue
        size_mb, count = _scan_directory_size(path)
        if size_mb >= 0.5 or cid in {"user_temp", "dx_shader", "nvidia_dxcache", "pip_cache"}:
            targets.append(
                CacheTarget(
                    id=cid,
                    tier=tier,  # type: ignore[arg-type]
                    tier_label=tier_label,
                    name=name,
                    path=str(path),
                    size_mb=size_mb,
                    file_count=count,
                    safe_auto_clean=safe_auto,
                    description=desc,
                )
            )

    if downloads.exists():
        installer_mb = 0.0
        installer_count = 0
        cutoff = time.time() - (14 * 86400)
        try:
            for item in downloads.iterdir():
                if item.is_file() and item.suffix.lower() in {".exe", ".msi", ".iso", ".zip"}:
                    st = item.stat()
                    if st.st_size > 25 * 1024 * 1024 and st.st_mtime < cutoff:
                        installer_mb += st.st_size / (1024 ** 2)
                        installer_count += 1
        except (PermissionError, OSError):
            pass
        if installer_count > 0:
            targets.append(
                CacheTarget(
                    id="old_installers",
                    tier=3,
                    tier_label="Tier 3 (Interactive Review)",
                    name="Old Downloads Installers (>14d, >25MB)",
                    path=str(downloads),
                    size_mb=round(installer_mb, 2),
                    file_count=installer_count,
                    safe_auto_clean=False,
                    description="Old setup executables and archives in Downloads. Never auto-deleted without review.",
                )
            )

    tier1 = round(sum(t.size_mb for t in targets if t.tier == 1), 2)
    tier2 = round(sum(t.size_mb for t in targets if t.tier == 2), 2)
    tier3 = round(sum(t.size_mb for t in targets if t.tier == 3), 2)

    return CacheScanResponse(
        scanned_at=datetime.now(timezone.utc).isoformat(),
        total_reclaimable_mb=round(tier1 + tier2 + tier3, 2),
        tier1_mb=tier1,
        tier2_mb=tier2,
        tier3_mb=tier3,
        targets=sorted(targets, key=lambda t: (t.tier, -t.size_mb)),
    )


def clean_selected_caches(target_ids: list[str]) -> ExecutionResult:
    scan = scan_cleanable_caches()
    by_id = {t.id: t for t in scan.targets}
    selected = [by_id[tid] for tid in target_ids if tid in by_id and by_id[tid].safe_auto_clean]

    total_freed_mb = 0.0
    cleaned_items: list[str] = []
    for target in selected:
        freed_mb, files = _delete_directory_contents(Path(target.path))
        total_freed_mb += freed_mb
        cleaned_items.append(f"{target.name}: {freed_mb:.1f} MB ({files} files)")

    total_freed_mb = round(total_freed_mb, 2)
    msg = (
        f"Cleaned {len(cleaned_items)} cache targets and reclaimed {total_freed_mb:.1f} MB."
        if cleaned_items
        else "No eligible safe cache targets were selected or files were actively locked by running apps."
    )
    return ExecutionResult(
        ok=True,
        action_id="clean_caches",
        message=msg,
        reclaimed_disk_mb=total_freed_mb,
        details={"cleaned": cleaned_items},
    )


def trim_background_working_sets(
    target_processes: list[str] | None = None,
    min_rss_mb: float = 45.0,
) -> ExecutionResult:
    """Safely trim physical working sets of non-protected, non-whitelisted background processes."""
    whitelist = set(get_whitelist())
    psapi = ctypes.windll.psapi
    kernel32 = ctypes.windll.kernel32
    before_avail_mb = psutil.virtual_memory().available / (1024 ** 2)

    trimmed_names: dict[str, float] = {}
    skipped_protected = 0
    target_set = {t.lower() for t in target_processes} if target_processes else None

    for proc in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            pid = proc.info["pid"]
            pname = (proc.info["name"] or "").lower()
            if pid <= 4 or pid == os.getpid():
                continue
            if pname in PROTECTED_SYSTEM_PROCESSES:
                skipped_protected += 1
                continue
            if target_set is None and pname in whitelist:
                continue
            if target_set is not None and pname not in target_set:
                continue

            mem = proc.info["memory_info"]
            rss_mb = (mem.rss / (1024 ** 2)) if mem else 0.0
            if target_set is None and rss_mb < min_rss_mb:
                continue

            handle = kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not handle:
                continue
            try:
                if psapi.EmptyWorkingSet(handle):
                    trimmed_names[pname] = trimmed_names.get(pname, 0.0) + rss_mb
            finally:
                kernel32.CloseHandle(handle)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    after_avail_mb = psutil.virtual_memory().available / (1024 ** 2)
    delta_mb = round(max(0.0, after_avail_mb - before_avail_mb), 1)
    top_trimmed = sorted(trimmed_names.items(), key=lambda kv: kv[1], reverse=True)[:8]

    return ExecutionResult(
        ok=True,
        action_id="trim_working_sets",
        message=f"Trimmed {len(trimmed_names)} background app groups; OS available RAM increased by {delta_mb:.1f} MB.",
        reclaimed_ram_mb=delta_mb,
        details={
            "trimmed_groups": [{"name": k, "touched_rss_mb": round(v, 1)} for k, v in top_trimmed],
            "protected_skipped": skipped_protected,
        },
    )


def set_process_efficiency_mode(process_name: str, enable: bool = True) -> ExecutionResult:
    """Toggle Windows 11 EcoQoS (Efficiency Mode) + BelowNormal priority on a non-system process."""
    target = process_name.strip().lower()
    if target in PROTECTED_SYSTEM_PROCESSES:
        return ExecutionResult(
            ok=False,
            action_id="enable_eco_qos",
            message=f"{process_name} is a protected Windows system process and cannot be throttled.",
        )

    kernel32 = ctypes.windll.kernel32
    state = PROCESS_POWER_THROTTLING_STATE()
    state.Version = PROCESS_POWER_THROTTLING_CURRENT_VERSION
    state.ControlMask = PROCESS_POWER_THROTTLING_EXECUTION_SPEED
    state.StateMask = PROCESS_POWER_THROTTLING_EXECUTION_SPEED if enable else 0

    affected = 0
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            if (proc.info["name"] or "").lower() != target:
                continue
            pid = proc.info["pid"]
            if pid == os.getpid():
                continue
            handle = kernel32.OpenProcess(PROCESS_SET_INFORMATION | PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not handle:
                continue
            try:
                ok_throttle = kernel32.SetProcessInformation(
                    handle,
                    PROCESS_INFORMATION_POWER_THROTTLING,
                    ctypes.byref(state),
                    ctypes.sizeof(state),
                )
                prio = BELOW_NORMAL_PRIORITY_CLASS if enable else NORMAL_PRIORITY_CLASS
                kernel32.SetPriorityClass(handle, prio)
                if ok_throttle:
                    affected += 1
            finally:
                kernel32.CloseHandle(handle)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    if affected == 0:
        return ExecutionResult(
            ok=False,
            action_id="enable_eco_qos",
            message=f"No accessible running processes matched '{process_name}'.",
        )

    mode_str = "enabled" if enable else "restored to normal priority"
    rid = record_rollback(
        action_type="eco_qos",
        target=target,
        previous_state={"enable": not enable},
        new_state={"enable": enable},
        summary=f"Efficiency Mode {mode_str} on {target} ({affected} procs)",
    )
    return ExecutionResult(
        ok=True,
        action_id="enable_eco_qos",
        message=f"Efficiency Mode (EcoQoS) {mode_str} across {affected} instances of {process_name}.",
        rollback_id=rid,
    )


def flush_standby_ram() -> ExecutionResult:
    if not is_user_admin():
        return ExecutionResult(
            ok=False,
            action_id="flush_standby_list",
            message="Standby List purge requires Windows Administrator privilege (SeProfileSingleProcessPrivilege). Confirm elevation prompt to run safely.",
            requires_elevation=True,
        )
    before_mb = psutil.virtual_memory().available / (1024 ** 2)
    ok, code = purge_standby_list()
    after_mb = psutil.virtual_memory().available / (1024 ** 2)
    delta_mb = round(max(0.0, after_mb - before_mb), 1)
    if not ok:
        return ExecutionResult(
            ok=False,
            action_id="flush_standby_list",
            message=f"Windows denied NtSetSystemInformation standby flush (status {code}).",
        )
    return ExecutionResult(
        ok=True,
        action_id="flush_standby_list",
        message=f"Flushed Modified & Standby page lists. Available physical RAM increased by {delta_mb:.1f} MB.",
        reclaimed_ram_mb=delta_mb,
    )


def set_power_plan(plan: str) -> ExecutionResult:
    plan_guids = {
        "balanced": ("381b4222-f694-41f0-9685-ff5bb260df2e", "Balanced"),
        "high_performance": ("8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c", "High performance"),
        "power_saver": ("a1841308-3541-4fab-bc81-f71556f20b4a", "Power saver"),
    }
    key = plan.lower().strip()
    if key not in plan_guids:
        return ExecutionResult(ok=False, action_id="set_power_plan", message=f"Unknown power plan '{plan}'.")

    # Capture current GUID for rollback
    prev_res = subprocess.run(
        ["powercfg", "/getactivescheme"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=2.0,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    prev_guid = ""
    for token in prev_res.stdout.split():
        if len(token) == 36 and token.count("-") == 4:
            prev_guid = token
            break

    target_guid, label = plan_guids[key]
    res = subprocess.run(
        ["powercfg", "/setactive", target_guid],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=3.0,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if res.returncode != 0:
        return ExecutionResult(
            ok=False,
            action_id="set_power_plan",
            message=f"Could not activate {label} power plan (this system may use Modern Standby restricting legacy schemes).",
        )

    rid = None
    if prev_guid and prev_guid.lower() != target_guid.lower():
        rid = record_rollback(
            action_type="power_plan",
            target=label,
            previous_state={"guid": prev_guid},
            new_state={"guid": target_guid},
            summary=f"Switched Power Plan to {label}",
        )
    return ExecutionResult(
        ok=True,
        action_id="set_power_plan",
        message=f"Active Windows Power Plan switched to {label}.",
        rollback_id=rid,
    )


def toggle_startup_item(name: str, enable: bool) -> ExecutionResult:
    subkey = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
    # Byte[0]=2 enabled, Byte[0]=3 disabled in Windows StartupApproved binary blob (12 bytes)
    enabled_blob = bytes([2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])
    disabled_blob = bytes([3, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, subkey) as key:
            prev_val = None
            try:
                prev_val, _ = winreg.QueryValueEx(key, name)
            except OSError:
                prev_val = enabled_blob
            winreg.SetValueEx(key, name, 0, winreg.REG_BINARY, enabled_blob if enable else disabled_blob)
        rid = record_rollback(
            action_type="startup_item",
            target=name,
            previous_state={"enabled": not enable},
            new_state={"enabled": enable},
            summary=f"{'Enabled' if enable else 'Disabled'} startup entry '{name}'",
        )
        return ExecutionResult(
            ok=True,
            action_id="toggle_startup_item",
            message=f"Startup item '{name}' {'enabled' if enable else 'disabled'} safely via StartupApproved.",
            rollback_id=rid,
        )
    except Exception as exc:
        return ExecutionResult(
            ok=False,
            action_id="toggle_startup_item",
            message=f"Failed to modify startup entry '{name}': {exc}",
        )


def flush_dns_cache() -> ExecutionResult:
    res = subprocess.run(
        ["ipconfig", "/flushdns"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=3.0,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    combined = (res.stdout + " " + res.stderr).lower()
    if res.returncode == 0:
        return ExecutionResult(
            ok=True,
            action_id="flush_dns",
            message="Windows DNS Resolver cache flushed.",
        )
    if "elevation" in combined:
        return ExecutionResult(
            ok=False,
            action_id="flush_dns",
            message="Flushing the Windows DNS cache requires Administrator privilege on this Windows build.",
            requires_elevation=True,
        )
    return ExecutionResult(
        ok=False,
        action_id="flush_dns",
        message="Failed to flush DNS resolver cache.",
    )


def activate_mode_profile(profile_id: str) -> ExecutionResult:
    prof = MODE_PROFILES.get(profile_id.lower().strip())
    if not prof:
        return ExecutionResult(ok=False, action_id="activate_profile", message=f"Unknown profile '{profile_id}'.")

    notes: list[str] = []
    reclaimed_mb = 0.0
    needs_elev = False

    pp_res = set_power_plan(prof["power_plan"])
    notes.append(pp_res.message)

    if prof.get("trim_ram"):
        trim_res = trim_background_working_sets()
        reclaimed_mb += trim_res.reclaimed_ram_mb
        notes.append(trim_res.message)

    throttled_apps = 0
    for app_name in prof.get("eco_qos_targets", []):
        eco_res = set_process_efficiency_mode(app_name, enable=True)
        if eco_res.ok:
            throttled_apps += 1
    if throttled_apps > 0:
        notes.append(f"Applied Efficiency Mode (EcoQoS) to {throttled_apps} background app groups.")

    if prof.get("flush_standby"):
        sb_res = flush_standby_ram()
        if sb_res.ok:
            reclaimed_mb += sb_res.reclaimed_ram_mb
        elif sb_res.requires_elevation:
            needs_elev = True
        notes.append(sb_res.message)

    return ExecutionResult(
        ok=True,
        action_id="activate_profile",
        message=f"Activated {prof['name']}. " + " ".join(notes),
        reclaimed_ram_mb=round(reclaimed_mb, 1),
        requires_elevation=needs_elev,
        details={"profile": prof["id"], "steps": notes},
    )


def get_defender_status() -> DefenderStatusResponse:
    mp_cmd = Path(r"C:\Program Files\Windows Defender\MpCmdRun.exe")
    with _DEFENDER_LOCK:
        active_running = bool(_DEFENDER_STATE["running"])
        active_type = _DEFENDER_STATE["scan_type"]
        last_res = _DEFENDER_STATE["last_result"]

    try:
        ps_cmd = (
            "Get-MpComputerStatus | Select-Object RealTimeProtectionEnabled,AntivirusEnabled,"
            "AntivirusSignatureVersion,QuickScanAge | ConvertTo-Json -Compress"
        )
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=4.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode == 0 and res.stdout.strip():
            data = json.loads(res.stdout)
            age_raw = data.get("QuickScanAge")
            age = int(age_raw) if isinstance(age_raw, (int, float)) and age_raw < 10000 else None
            return DefenderStatusResponse(
                available=mp_cmd.exists() or True,
                realtime_protection=bool(data.get("RealTimeProtectionEnabled", False)),
                antivirus_enabled=bool(data.get("AntivirusEnabled", False)),
                signature_version=str(data.get("AntivirusSignatureVersion") or ""),
                last_quick_scan_age_days=age,
                active_scan_running=active_running,
                active_scan_type=active_type,
                last_scan_result=last_res,
            )
    except Exception:
        pass
    return DefenderStatusResponse(
        available=mp_cmd.exists(),
        realtime_protection=False,
        antivirus_enabled=False,
        active_scan_running=active_running,
        active_scan_type=active_type,
        last_scan_result=last_res,
    )


def _run_defender_worker(scan_type_num: int, label: str) -> None:
    mp_cmd = Path(r"C:\Program Files\Windows Defender\MpCmdRun.exe")
    try:
        res = subprocess.run(
            [str(mp_cmd), "-Scan", "-ScanType", str(scan_type_num)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = (res.stdout + " " + res.stderr).strip()
        summary = (
            f"Windows Defender {label} finished cleanly with no threats detected."
            if res.returncode == 0
            else (f"Windows Defender {label} detected threats or stopped (code {res.returncode}): {out[:200]}")
        )
    except Exception as exc:
        summary = f"Windows Defender {label} failed: {exc}"
    with _DEFENDER_LOCK:
        _DEFENDER_STATE["running"] = False
        _DEFENDER_STATE["scan_type"] = None
        _DEFENDER_STATE["last_result"] = summary


def start_defender_scan(scan_type: str = "quick") -> ExecutionResult:
    mp_cmd = Path(r"C:\Program Files\Windows Defender\MpCmdRun.exe")
    if not mp_cmd.exists():
        return ExecutionResult(
            ok=False,
            action_id=f"defender_{scan_type}_scan",
            message="Windows Defender MpCmdRun.exe was not found on this system.",
        )

    with _DEFENDER_LOCK:
        if _DEFENDER_STATE["running"]:
            return ExecutionResult(
                ok=True,
                action_id=f"defender_{scan_type}_scan",
                message=f"A Windows Defender {_DEFENDER_STATE['scan_type']} scan is already running in the background.",
            )
        stype = "full" if scan_type == "full" else "quick"
        snum = 2 if stype == "full" else 1
        _DEFENDER_STATE["running"] = True
        _DEFENDER_STATE["scan_type"] = stype
        _DEFENDER_STATE["started_at"] = datetime.now(timezone.utc).isoformat()
        _DEFENDER_STATE["last_result"] = f"Running {stype} scan..."

    t = threading.Thread(
        target=_run_defender_worker,
        args=(snum, f"{stype.title()} Scan"),
        daemon=True,
        name="voider-defender-scan",
    )
    t.start()
    return ExecutionResult(
        ok=True,
        action_id=f"defender_{stype}_scan",
        message=f"Started Windows Defender {stype.title()} Scan via MpCmdRun. Running safely in the background.",
        details={"scan_type": stype, "started": True},
    )


def update_defender_signatures() -> ExecutionResult:
    mp_cmd = Path(r"C:\Program Files\Windows Defender\MpCmdRun.exe")
    if not mp_cmd.exists():
        return ExecutionResult(ok=False, action_id="defender_update_signatures", message="MpCmdRun.exe not found.")
    try:
        res = subprocess.run(
            [str(mp_cmd), "-SignatureUpdate"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        ok = res.returncode == 0
        return ExecutionResult(
            ok=ok,
            action_id="defender_update_signatures",
            message="Windows Defender security definitions updated." if ok else f"Signature update exited with code {res.returncode}.",
        )
    except Exception as exc:
        return ExecutionResult(ok=False, action_id="defender_update_signatures", message=f"Signature update failed: {exc}")


def close_user_application(process_name: str) -> ExecutionResult:
    target = process_name.strip().lower()
    if not target:
        return ExecutionResult(ok=False, action_id="close_app", message="No application name specified.")
    if not target.endswith(".exe"):
        target_exe = f"{target}.exe"
    else:
        target_exe = target

    if target_exe in PROTECTED_SYSTEM_PROCESSES or target in PROTECTED_SYSTEM_PROCESSES:
        return ExecutionResult(
            ok=False,
            action_id="close_app",
            message=f"{process_name} is a protected OS or Voider process and cannot be terminated.",
        )

    closed = 0
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            pname = (proc.info["name"] or "").lower()
            if pname == target_exe or pname.replace(".exe", "") == target.replace(".exe", ""):
                if proc.info["pid"] == os.getpid():
                    continue
                proc.terminate()
                closed += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    if closed == 0:
        return ExecutionResult(
            ok=False,
            action_id="close_app",
            message=f"No running user process matched '{process_name}'.",
        )
    return ExecutionResult(
        ok=True,
        action_id="close_app",
        message=f"Sent graceful close signal to {closed} process(es) matching {target_exe}.",
    )


def open_windows_page(page: str) -> ExecutionResult:
    uri_map = {
        "windowsdefender": ("ms-settings:windowsdefender", "Windows Security"),
        "windowsupdate": ("ms-settings:windowsupdate", "Windows Update"),
        "storagesense": ("ms-settings:storagesense", "Storage Settings"),
        "powersleep": ("ms-settings:powersleep", "Power and Sleep Settings"),
        "display": ("ms-settings:display", "Display Settings"),
        "startup": ("ms-settings:startupapps", "Startup Apps Settings"),
    }
    exe_map = {
        "taskmgr": ("taskmgr.exe", "Task Manager"),
        "eventvwr": ("eventvwr.msc", "Event Viewer"),
        "resmon": ("resmon.exe", "Resource Monitor"),
    }
    key = page.lower().strip()
    try:
        if key in uri_map:
            uri, label = uri_map[key]
            os.startfile(uri)  # type: ignore[attr-defined]
            return ExecutionResult(ok=True, action_id="open_windows_page", message=f"Opened {label}.")
        if key in exe_map:
            cmd, label = exe_map[key]
            os.startfile(cmd)  # type: ignore[attr-defined]
            return ExecutionResult(ok=True, action_id="open_windows_page", message=f"Opened {label}.")
    except Exception as exc:
        return ExecutionResult(ok=False, action_id="open_windows_page", message=f"Could not open '{page}': {exc}")
    return ExecutionResult(ok=False, action_id="open_windows_page", message=f"Unsupported Windows page '{page}'.")


def execute_action(action_id: str, params: dict[str, Any]) -> ExecutionResult:
    if action_id == "trim_working_sets":
        return trim_background_working_sets(
            target_processes=params.get("targets"),
            min_rss_mb=float(params.get("min_rss_mb", 45.0)),
        )
    if action_id == "flush_standby_list":
        return flush_standby_ram()
    if action_id == "enable_eco_qos":
        return set_process_efficiency_mode(
            str(params.get("process_name", "")),
            enable=bool(params.get("enable", True)),
        )
    if action_id == "clean_caches":
        target_ids = params.get("target_ids")
        if not target_ids:
            scan = scan_cleanable_caches()
            cat = str(params.get("category", "all_safe")).lower()
            category_map = {
                "temp": {"user_temp", "windows_temp", "wer_dumps"},
                "browser": {"chrome_cache", "edge_cache", "brave_cache"},
                "shaders": {"dx_shader", "nvidia_dxcache", "nvidia_glcache"},
                "dev": {"pip_cache", "uv_cache", "npm_cache"},
            }
            if cat in category_map:
                allowed = category_map[cat]
                target_ids = [t.id for t in scan.targets if t.safe_auto_clean and t.id in allowed]
            else:
                tier_cap = int(params.get("max_tier", 2))
                target_ids = [t.id for t in scan.targets if t.safe_auto_clean and t.tier <= tier_cap]
        return clean_selected_caches(target_ids)
    if action_id == "defender_status":
        st = get_defender_status()
        rt = "enabled" if st.realtime_protection else "disabled or unavailable"
        age = f" Last quick scan: {st.last_quick_scan_age_days}d ago." if st.last_quick_scan_age_days is not None else ""
        return ExecutionResult(
            ok=True,
            action_id="defender_status",
            message=f"Windows Defender real-time protection is {rt} (Definitions {st.signature_version or 'detected'}).{age}",
            details=st.model_dump(),
        )
    if action_id == "defender_quick_scan":
        return start_defender_scan("quick")
    if action_id == "defender_full_scan":
        return start_defender_scan("full")
    if action_id == "defender_update_signatures":
        return update_defender_signatures()
    if action_id == "close_app":
        return close_user_application(str(params.get("process_name", "")))
    if action_id == "open_windows_page":
        return open_windows_page(str(params.get("page", "windowsdefender")))
    if action_id == "set_power_plan":
        return set_power_plan(str(params.get("plan", "balanced")))
    if action_id == "toggle_startup_item":
        return toggle_startup_item(str(params.get("name", "")), bool(params.get("enable", False)))
    if action_id == "flush_dns":
        return flush_dns_cache()
    if action_id == "activate_profile":
        return activate_mode_profile(str(params.get("profile_id", "work")))
    if action_id == "enable_game_mode":
        try:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\GameBar") as key:
                winreg.SetValueEx(key, "AutoGameModeEnabled", 0, winreg.REG_DWORD, 1)
            rid = record_rollback(
                "game_mode",
                "AutoGameModeEnabled",
                {"enabled": False},
                {"enabled": True},
                "Enabled Windows Game Mode",
            )
            return ExecutionResult(ok=True, action_id=action_id, message="Enabled Windows Game Mode.", rollback_id=rid)
        except Exception as exc:
            return ExecutionResult(ok=False, action_id=action_id, message=f"Failed to enable Game Mode: {exc}")

    return ExecutionResult(ok=False, action_id=action_id, message=f"Unsupported action '{action_id}'.")


def undo_rollback(rollback_id: int) -> ExecutionResult:
    row = get_rollback(rollback_id)
    if not row:
        return ExecutionResult(ok=False, action_id="rollback", message="Rollback record not found.")
    if row["undone"]:
        return ExecutionResult(ok=False, action_id="rollback", message="This change has already been rolled back.")

    prev = json.loads(row["previous_state_json"])
    atype = row["action_type"]

    if atype == "power_plan" and prev.get("guid"):
        res = subprocess.run(
            ["powercfg", "/setactive", prev["guid"]],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode == 0:
            mark_rollback_undone(rollback_id)
            return ExecutionResult(ok=True, action_id="rollback", message="Restored previous Windows Power Plan.")
        return ExecutionResult(ok=False, action_id="rollback", message="Could not restore previous power plan GUID.")

    if atype == "eco_qos":
        res = set_process_efficiency_mode(row["target"], enable=bool(prev.get("enable", False)))
        if res.ok:
            mark_rollback_undone(rollback_id)
            return ExecutionResult(ok=True, action_id="rollback", message=f"Reverted Efficiency Mode on {row['target']}.")
        return res

    if atype == "startup_item":
        res = toggle_startup_item(row["target"], enable=bool(prev.get("enabled", True)))
        if res.ok:
            mark_rollback_undone(rollback_id)
            return ExecutionResult(ok=True, action_id="rollback", message=f"Restored startup state for {row['target']}.")
        return res

    if atype == "game_mode":
        try:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\GameBar") as key:
                winreg.SetValueEx(key, "AutoGameModeEnabled", 0, winreg.REG_DWORD, 1 if prev.get("enabled") else 0)
            mark_rollback_undone(rollback_id)
            return ExecutionResult(ok=True, action_id="rollback", message="Restored previous Game Mode setting.")
        except Exception as exc:
            return ExecutionResult(ok=False, action_id="rollback", message=str(exc))

    if atype == "apply_optimizations" and isinstance(prev.get("changes"), dict):
        from .storage_tools import apply_optimization_toggles

        res, _ = apply_optimization_toggles(prev["changes"])
        if res.ok:
            mark_rollback_undone(rollback_id)
            return ExecutionResult(ok=True, action_id="rollback", message="Reverted previous System Optimization settings.")
        return res

    if atype == "toggle_startup" and prev.get("location"):
        from .storage_tools import toggle_startup_item as storage_toggle_startup

        res = storage_toggle_startup(row["target"], prev["location"], bool(prev.get("enabled", True)))
        if res.ok:
            mark_rollback_undone(rollback_id)
            return ExecutionResult(ok=True, action_id="rollback", message=f"Restored startup item '{row['target']}'.")
        return res

    return ExecutionResult(ok=False, action_id="rollback", message=f"Rollback not supported for '{atype}'.")
