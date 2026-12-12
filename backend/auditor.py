from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import subprocess
import winreg
from typing import Any

import win32evtlog

from .models import (
    EventLogEntry,
    LogsAuditResponse,
    SettingAuditItem,
    SettingsAuditResponse,
    StartupItem,
)

# Real Windows Event ID knowledge base for plain-English diagnostics.
EVENT_KNOWLEDGE_BASE: dict[int, tuple[str, str, str, str | None]] = {
    41: (
        "Unexpected system reboot or power loss (Kernel-Power 41)",
        "Windows restarted without shutting down cleanly. Often caused by unstable overclock/undervolt, GPU power spikes, or hard power off.",
        "Check CPU/GPU thermals, PSU rails, and disable Fast Startup if happening on wake.",
        "toggle_fast_startup",
    ),
    1000: (
        "Application crash fault (Event 1000)",
        "A desktop application terminated unexpectedly due to an unhandled access violation or memory fault.",
        "Inspect the named binary/module; if related to memory exhaustion, trim idle RAM or verify Pagefile.",
        "trim_working_sets",
    ),
    1001: (
        "Windows Error Reporting / LiveKernelEvent (Event 1001)",
        "Windows logged a kernel bugcheck, BSOD, or silent driver recovery bucket.",
        "Check Minidump files and update GPU/chipset drivers if Display or WHEA appears.",
        None,
    ),
    1002: (
        "Application hang / UI freeze (Event 1002)",
        "An application stopped responding to Windows message pump for over 5 seconds.",
        "Often triggered by disk queue saturation or RAM paging spikes.",
        "scan_caches",
    ),
    2004: (
        "Low virtual memory / Resource Exhaustion (Event 2004)",
        "Windows diagnosed that virtual memory commit approached saturation and warned heavy processes.",
        "Trim working sets, flush Standby RAM, and ensure system-managed Pagefile is enabled.",
        "trim_working_sets",
    ),
    4101: (
        "Display driver stopped responding and recovered (TDR 4101)",
        "GPU driver timed out during a compute/render workload and Windows reset the graphics pipeline.",
        "Free background VRAM hogs before running heavy AI/games, verify GPU temperatures, and update NVIDIA/AMD driver.",
        "activate_profile",
    ),
    6008: (
        "Previous shutdown was unexpected (Event 6008)",
        "System detected an unclean shutdown on the previous boot.",
        "Pair with Event 41 and Minidump checks to isolate power vs driver hang.",
        None,
    ),
    7000: (
        "Background service failed to start (Event 7000)",
        "A registered Windows service timed out or pointed to a missing executable.",
        "Check orphaned third-party services or updaters.",
        None,
    ),
    7031: (
        "Windows service crashed unexpectedly (Event 7031)",
        "A background service terminated unexpectedly and scheduled a restart recovery.",
        "Inspect recurring service crashes to remove silent CPU/log churn.",
        None,
    ),
    7034: (
        "Windows service terminated unexpectedly (Event 7034)",
        "A service stopped without a clean exit code.",
        "Monitor whether it restarts repeatedly and impacts boot or idle CPU.",
        None,
    ),
    10016: (
        "DCOM permissions warning (Event 10016)",
        "Routine Windows COM component permission notice. Benign unless occurring thousands of times per hour.",
        "Safe to ignore; do not edit Component Services registry permissions unnecessarily.",
        None,
    ),
    153: (
        "Storage I/O operation retried (Disk 153)",
        "Windows retried a disk read/write request after controller timeout.",
        "Check SSD health, free disk space (>15% recommended), and NVMe cable/thermals.",
        "scan_caches",
    ),
}

LEVEL_MAP = {
    1: "Critical",
    2: "Error",
    3: "Warning",
    4: "Info",
    5: "Verbose",
}


def scan_windows_event_logs(hours: int = 48, max_events_per_channel: int = 250) -> LogsAuditResponse:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    grouped: dict[tuple[str, int, str], dict[str, Any]] = {}
    critical_count = 0
    error_count = 0
    warning_count = 0

    for channel in ("System", "Application"):
        handle = None
        try:
            handle = win32evtlog.OpenEventLog(None, channel)
            flags = win32evtlog.EVENTLOG_BACKWARDS_READ | win32evtlog.EVENTLOG_SEQUENTIAL_READ
            seen = 0
            while seen < max_events_per_channel:
                events = win32evtlog.ReadEventLog(handle, flags, 0)
                if not events:
                    break
                for ev in events:
                    seen += 1
                    ev_time = ev.TimeGenerated
                    if ev_time.tzinfo is None:
                        ev_dt = ev_time.replace(tzinfo=timezone.utc)
                    else:
                        ev_dt = ev_time.astimezone(timezone.utc)
                    if ev_dt < cutoff:
                        seen = max_events_per_channel
                        break

                    ev_type = ev.EventType
                    # 1=Error, 2=Warning, 4=Info, 8/16=Audit
                    if ev_type == 1:
                        level_str = "Error"
                        error_count += 1
                    elif ev_type == 2:
                        level_str = "Warning"
                        warning_count += 1
                    else:
                        continue

                    event_id = ev.EventID & 0xFFFF
                    if event_id in (41, 6008, 1001):
                        level_str = "Critical"
                        critical_count += 1
                        if ev_type == 1:
                            error_count = max(0, error_count - 1)

                    source = str(ev.SourceName or "Windows")
                    if event_id == 10016:
                        # Skip noisy benign DCOM warnings unless critical diagnostics needed
                        continue

                    inserts = [str(s) for s in (ev.StringInserts or []) if s]
                    excerpt = " | ".join(inserts)[:240] if inserts else f"{source} reported Event ID {event_id}."
                    key = (channel, event_id, source)
                    if key not in grouped:
                        kb = EVENT_KNOWLEDGE_BASE.get(event_id)
                        if kb:
                            plain_title, diagnosis, fix_hint, action_id = kb
                        else:
                            plain_title = f"{source} {level_str} (Event {event_id})"
                            diagnosis = f"{source} logged {level_str.lower()} code {event_id} in the Windows {channel} log."
                            fix_hint = "Review details if the issue correlates with app instability or spikes."
                            action_id = None

                        grouped[key] = {
                            "id": f"{channel}_{event_id}_{source}".replace(" ", "_"),
                            "channel": channel,
                            "event_id": event_id,
                            "level": level_str,
                            "source": source,
                            "last_seen": ev_dt.isoformat(),
                            "count": 1,
                            "plain_title": plain_title,
                            "diagnosis": diagnosis,
                            "raw_excerpt": excerpt,
                            "fix_hint": fix_hint,
                            "action_id": action_id,
                        }
                    else:
                        grouped[key]["count"] += 1
                if seen >= max_events_per_channel:
                    break
        except Exception:
            continue
        finally:
            if handle is not None:
                try:
                    win32evtlog.CloseEventLog(handle)
                except Exception:
                    pass

    minidump_dir = Path(r"C:\Windows\Minidump")
    minidump_count = 0
    try:
        if minidump_dir.exists():
            minidump_count = len(list(minidump_dir.glob("*.dmp")))
    except Exception:
        minidump_count = 0

    severity_rank = {"Critical": 0, "Error": 1, "Warning": 2}
    entries = [EventLogEntry(**v) for v in grouped.values()]
    entries.sort(key=lambda e: (severity_rank.get(e.level, 3), -e.count, e.last_seen))

    return LogsAuditResponse(
        scanned_hours=hours,
        critical_count=critical_count,
        error_count=error_count,
        warning_count=warning_count,
        minidump_count=minidump_count,
        entries=entries[:30],
    )


def _get_active_power_plan() -> tuple[str, str]:
    try:
        res = subprocess.run(
            ["powercfg", "/getactivescheme"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=2.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        m = re.search(r"([0-9a-fA-F-]{36})\s+\((.+?)\)", res.stdout)
        if m:
            return m.group(1), m.group(2)
    except Exception:
        pass
    return "", "Unknown"


def _read_reg_dword(root: int, path: str, name: str, default: int | None = None) -> int | None:
    try:
        with winreg.OpenKey(root, path) as key:
            val, _ = winreg.QueryValueEx(key, name)
            return int(val)
    except Exception:
        return default


def _read_reg_str(root: int, path: str, name: str, default: str = "") -> str:
    try:
        with winreg.OpenKey(root, path) as key:
            val, _ = winreg.QueryValueEx(key, name)
            return str(val)
    except Exception:
        return default


def _list_startup_items() -> list[StartupItem]:
    items: list[StartupItem] = []
    approved_disabled: set[str] = set()
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run",
        ) as key:
            i = 0
            while True:
                try:
                    name, raw_val, _ = winreg.EnumValue(key, i)
                    i += 1
                    if isinstance(raw_val, (bytes, bytearray)) and len(raw_val) > 0:
                        # In Windows StartupApproved, byte 0 != 2 (e.g., 3, 7) means disabled
                        if raw_val[0] not in (2, 6):
                            approved_disabled.add(name.lower())
                except OSError:
                    break
    except Exception:
        pass

    run_locations = [
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", "HKCU Run"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Run", "HKLM Run"),
    ]
    for root, subkey, label in run_locations:
        try:
            with winreg.OpenKey(root, subkey) as key:
                i = 0
                while True:
                    try:
                        name, cmd, _ = winreg.EnumValue(key, i)
                        i += 1
                        cmd_str = str(cmd)
                        lower_cmd = cmd_str.lower()
                        impact = "low"
                        if any(h in lower_cmd for h in ("onedrive", "teams", "steam", "epic", "discord", "adobe", "docker")):
                            impact = "high"
                        elif any(m in lower_cmd for m in ("spotify", "updater", "helper", "chrome", "edge")):
                            impact = "medium"
                        items.append(
                            StartupItem(
                                name=name,
                                command=cmd_str,
                                location=label,
                                enabled=name.lower() not in approved_disabled,
                                impact_estimate=impact,
                            )
                        )
                    except OSError:
                        break
        except Exception:
            continue

    return items


def audit_pc_settings() -> SettingsAuditResponse:
    guid, plan_name = _get_active_power_plan()
    settings: list[SettingAuditItem] = []

    # 1. Power Plan
    is_balanced_or_high = any(k in plan_name.lower() for k in ("high", "ultimate", "balanced"))
    is_power_saver = "saver" in plan_name.lower()
    settings.append(
        SettingAuditItem(
            id="power_plan",
            category="Compute & Thermals",
            title="Windows Power Plan",
            current_value=plan_name,
            recommended_value="High Performance (plugged in) / Balanced",
            status="suboptimal" if is_power_saver else ("optimal" if "high" in plan_name.lower() or "ultimate" in plan_name.lower() else "info"),
            impact="high",
            explanation="Power Saver caps CPU boost clocks and increases frame/compile latency on desktop hardware.",
            can_auto_fix=True,
            action_id="set_power_plan",
            action_params={"plan": "high_performance" if "balanced" in plan_name.lower() or is_power_saver else "balanced"},
        )
    )

    # 2. Hardware-Accelerated GPU Scheduling (HAGS)
    hags_val = _read_reg_dword(
        winreg.HKEY_LOCAL_MACHINE,
        r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers",
        "HwSchMode",
    )
    hags_on = hags_val == 2
    settings.append(
        SettingAuditItem(
            id="hags",
            category="GPU & Graphics",
            title="Hardware Accelerated GPU Scheduling",
            current_value="Enabled" if hags_on else ("Disabled" if hags_val == 1 else "Default"),
            recommended_value="Enabled (for modern RTX/RX GPUs)",
            status="optimal" if hags_on else "info",
            impact="medium",
            explanation="Offloads high-frequency GPU scheduling queues from CPU to the dedicated GPU scheduling processor.",
            can_auto_fix=False,
        )
    )

    # 3. Windows Game Mode
    game_mode = _read_reg_dword(
        winreg.HKEY_CURRENT_USER,
        r"Software\Microsoft\GameBar",
        "AutoGameModeEnabled",
        default=1,
    )
    gm_on = game_mode == 1
    settings.append(
        SettingAuditItem(
            id="game_mode",
            category="Scheduling",
            title="Windows Game Mode",
            current_value="Enabled" if gm_on else "Disabled",
            recommended_value="Enabled",
            status="optimal" if gm_on else "suboptimal",
            impact="medium",
            explanation="Prevents Windows Update restarts and suppresses background polling during full-screen GPU workloads.",
            can_auto_fix=not gm_on,
            action_id="enable_game_mode" if not gm_on else None,
        )
    )

    # 4. Pagefile configuration
    pagefile_cfg = _read_reg_str(
        winreg.HKEY_LOCAL_MACHINE,
        r"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management",
        "PagingFiles",
        default="",
    )
    auto_pf = _read_reg_dword(
        winreg.HKEY_LOCAL_MACHINE,
        r"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management",
        "AutomaticManagedPagefile",
        default=1,
    )
    pf_ok = bool(auto_pf == 1 or pagefile_cfg.strip())
    settings.append(
        SettingAuditItem(
            id="pagefile",
            category="Memory & Virtual RAM",
            title="Windows Pagefile Configuration",
            current_value="System Managed" if auto_pf == 1 else (pagefile_cfg or "Disabled"),
            recommended_value="System Managed on NVMe SSD",
            status="optimal" if pf_ok else "suboptimal",
            impact="high",
            explanation="Disabling Pagefile risks sudden Out-Of-Memory crashes when Commit Charge spikes under heavy IDE/AI loads.",
            can_auto_fix=False,
        )
    )

    # 5. Fast Startup
    hiberboot = _read_reg_dword(
        winreg.HKEY_LOCAL_MACHINE,
        r"SYSTEM\CurrentControlSet\Control\Session Manager\Power",
        "HiberbootEnabled",
        default=1,
    )
    settings.append(
        SettingAuditItem(
            id="fast_startup",
            category="Kernel & Stability",
            title="Windows Fast Startup",
            current_value="Enabled" if hiberboot == 1 else "Disabled",
            recommended_value="Disabled on fast NVMe desktops (cleaner kernel uptime)",
            status="info" if hiberboot == 1 else "optimal",
            impact="low",
            explanation="Fast Startup saves kernel session to hiberfil.sys across shutdowns, accumulating stale uptime and driver states.",
            can_auto_fix=False,
        )
    )

    # 6. Storage Sense
    ss_enabled = _read_reg_dword(
        winreg.HKEY_CURRENT_USER,
        r"Software\Microsoft\Windows\CurrentVersion\StorageSense\Parameters\StoragePolicy",
        "01",
        default=0,
    )
    settings.append(
        SettingAuditItem(
            id="storage_sense",
            category="Storage Hygiene",
            title="Windows Storage Sense",
            current_value="Enabled" if ss_enabled == 1 else "Disabled",
            recommended_value="Enabled (or managed via Voider)",
            status="optimal" if ss_enabled == 1 else "info",
            impact="low",
            explanation="Automatically purges stale temporary files when Windows runs unattended.",
            can_auto_fix=False,
        )
    )

    startup_items = _list_startup_items()

    return SettingsAuditResponse(
        power_plan=plan_name,
        power_plan_guid=guid,
        settings=settings,
        startup_items=startup_items,
    )
