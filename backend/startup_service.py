import json
import os
from pathlib import Path
import subprocess
import winreg
from typing import Optional

from .db import record_rollback
from .models import ExecutionResult, StartupItem

STARTUP_APPROVED_PATHS = {
    r"HKCU\Run": (
        winreg.HKEY_CURRENT_USER,
        r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run",
    ),
    r"HKLM\Run": (
        winreg.HKEY_LOCAL_MACHINE,
        r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run",
    ),
    r"StartupFolder\User": (
        winreg.HKEY_CURRENT_USER,
        r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder",
    ),
    r"StartupFolder\Common": (
        winreg.HKEY_LOCAL_MACHINE,
        r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder",
    ),
}

LOCATION_ALIASES = {
    "HKCU Run": r"HKCU\Run",
    "HKCU\\Run": r"HKCU\Run",
    "HKLM Run": r"HKLM\Run",
    "HKLM\\Run": r"HKLM\Run",
    "HKCU RunOnce": r"HKCU\RunOnce",
    "HKCU\\RunOnce": r"HKCU\RunOnce",
    "HKLM RunOnce": r"HKLM\RunOnce",
    "HKLM\\RunOnce": r"HKLM\RunOnce",
    "StartupFolder\\User": r"StartupFolder\User",
    "StartupFolder\\Common": r"StartupFolder\Common",
    "ScheduledTask": "ScheduledTask",
}


def normalize_startup_location(location: str) -> str:
    loc = (location or "").strip()
    return LOCATION_ALIASES.get(loc, loc)


def _read_approved_disabled(hive: int, subkey: str) -> set[str]:
    disabled: set[str] = set()
    try:
        with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ) as key:
            i = 0
            while True:
                try:
                    name, raw_val, _ = winreg.EnumValue(key, i)
                    i += 1
                    if isinstance(raw_val, (bytes, bytearray)) and len(raw_val) > 0:
                        if raw_val[0] not in (2, 6):
                            disabled.add(name.lower())
                except OSError:
                    break
    except OSError:
        pass
    return disabled


def _estimate_impact(cmd_lower: str) -> tuple[str, int]:
    if any(h in cmd_lower for h in ("onedrive", "teams", "steam", "epic", "discord", "adobe", "docker")):
        return "high", 1800
    if any(m in cmd_lower for m in ("spotify", "updater", "helper", "chrome", "edge", "nvidia", "tray")):
        return "medium", 750
    return "low", 250


def list_all_startup_items() -> list[StartupItem]:
    items: list[StartupItem] = []

    approved_cache = {
        loc: _read_approved_disabled(hive, subkey)
        for loc, (hive, subkey) in STARTUP_APPROVED_PATHS.items()
    }

    reg_specs = [
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", r"HKCU\Run", False),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Run", r"HKLM\Run", True),
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\RunOnce", r"HKCU\RunOnce", False),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\RunOnce", r"HKLM\RunOnce", True),
    ]

    for hive, subkey, loc_label, req_admin in reg_specs:
        try:
            with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ) as key:
                i = 0
                while True:
                    try:
                        name, cmd, _ = winreg.EnumValue(key, i)
                        i += 1
                        cmd_str = str(cmd)
                        impact, delay_ms = _estimate_impact(cmd_str.lower())
                        disabled_set = approved_cache.get(loc_label, set())
                        items.append(
                            StartupItem(
                                name=name,
                                command=cmd_str,
                                location=loc_label,
                                enabled=name.lower() not in disabled_set,
                                impact_estimate=impact,  # type: ignore[arg-type]
                                boot_delay_ms_est=delay_ms,
                                can_toggle=loc_label in STARTUP_APPROVED_PATHS,
                                requires_admin=req_admin,
                            )
                        )
                    except OSError:
                        break
        except OSError:
            continue

    # Startup Folders (User + Common)
    appdata = os.environ.get("APPDATA", "")
    progdata = os.environ.get("ProgramData", r"C:\ProgramData")
    folder_specs = [
        (Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup", r"StartupFolder\User", False),
        (Path(progdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup", r"StartupFolder\Common", True),
    ]
    for folder, loc_label, req_admin in folder_specs:
        if not folder.exists():
            continue
        disabled_set = approved_cache.get(loc_label, set())
        try:
            for entry in folder.iterdir():
                if entry.name.lower() == "desktop.ini" or not entry.is_file():
                    continue
                impact, delay_ms = _estimate_impact(entry.name.lower())
                items.append(
                    StartupItem(
                        name=entry.name,
                        command=str(entry),
                        location=loc_label,
                        enabled=entry.name.lower() not in disabled_set,
                        impact_estimate=impact,  # type: ignore[arg-type]
                        boot_delay_ms_est=delay_ms,
                        can_toggle=True,
                        requires_admin=req_admin,
                    )
                )
        except OSError:
            continue

    # Logon Scheduled Tasks (non-Microsoft user/app tasks)
    try:
        ps = (
            "Get-ScheduledTask | Where-Object { $_.TaskPath -notlike '\\Microsoft\\*' -and "
            "($_.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger' }) } "
            "| Select-Object -First 25 TaskName, TaskPath, State | ConvertTo-Json -Compress"
        )
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=4.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode == 0 and res.stdout.strip():
            raw = json.loads(res.stdout)
            if isinstance(raw, dict):
                raw = [raw]
            for t in raw:
                tname = str(t.get("TaskName", "")).strip()
                tpath = str(t.get("TaskPath", "\\"))
                state = str(t.get("State", ""))
                if not tname:
                    continue
                impact, delay_ms = _estimate_impact(tname.lower())
                items.append(
                    StartupItem(
                        name=tname,
                        command=f"Task Scheduler: {tpath}{tname}",
                        location="ScheduledTask",
                        enabled=state.lower() not in ("disabled", "1"),
                        impact_estimate=impact,  # type: ignore[arg-type]
                        boot_delay_ms_est=delay_ms,
                        can_toggle=True,
                        requires_admin=True,
                    )
                )
    except Exception:
        pass

    return items


def find_startup_location(name: str, preferred_location: Optional[str] = None) -> Optional[str]:
    if preferred_location:
        norm = normalize_startup_location(preferred_location)
        if norm in STARTUP_APPROVED_PATHS or norm == "ScheduledTask":
            return norm
    for item in list_all_startup_items():
        if item.name.lower() == name.strip().lower():
            return item.location
    return None


def toggle_startup_entry(name: str, location: Optional[str], enable: bool) -> ExecutionResult:
    norm_loc = find_startup_location(name, location)
    if not norm_loc:
        return ExecutionResult(
            ok=False,
            action_id="toggle_startup_item",
            message=f"Could not find startup item '{name}'.",
        )

    if norm_loc == "ScheduledTask":
        verb = "Enable-ScheduledTask" if enable else "Disable-ScheduledTask"
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", f"{verb} -TaskName '{name.replace(chr(39), '')}'"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode == 0:
            rid = record_rollback(
                action_type="toggle_startup",
                target=name,
                previous_state={"location": norm_loc, "enabled": not enable},
                new_state={"location": norm_loc, "enabled": enable},
                summary=f"{'Enabled' if enable else 'Disabled'} scheduled logon task '{name}'.",
            )
            return ExecutionResult(
                ok=True,
                action_id="toggle_startup_item",
                message=f"{'Enabled' if enable else 'Disabled'} scheduled startup task '{name}'.",
                rollback_id=rid,
            )
        needs_admin = "denied" in (res.stderr or "").lower() or "access" in (res.stderr or "").lower()
        return ExecutionResult(
            ok=False,
            action_id="toggle_startup_item",
            message=f"Administrator permission required to modify scheduled task '{name}'.",
            requires_elevation=needs_admin,
        )

    if norm_loc not in STARTUP_APPROVED_PATHS:
        return ExecutionResult(
            ok=False,
            action_id="toggle_startup_item",
            message=f"Startup entries in '{norm_loc}' cannot be toggled safely via StartupApproved.",
        )

    hive, path = STARTUP_APPROVED_PATHS[norm_loc]
    # Windows StartupApproved binary: 02 00 ... = enabled, 03 00 ... = disabled
    data = bytes([0x02 if enable else 0x03, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])
    try:
        with winreg.CreateKey(hive, path) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_BINARY, data)
        rid = record_rollback(
            action_type="toggle_startup",
            target=name,
            previous_state={"location": norm_loc, "enabled": not enable},
            new_state={"location": norm_loc, "enabled": enable},
            summary=f"{'Enabled' if enable else 'Disabled'} startup item '{name}' ({norm_loc}).",
        )
        return ExecutionResult(
            ok=True,
            action_id="toggle_startup_item",
            message=f"{'Enabled' if enable else 'Disabled'} startup item '{name}' ({norm_loc}).",
            rollback_id=rid,
        )
    except PermissionError:
        return ExecutionResult(
            ok=False,
            action_id="toggle_startup_item",
            message=f"Administrator permission required to modify {norm_loc} startup item '{name}'.",
            requires_elevation=True,
        )
    except OSError as exc:
        return ExecutionResult(
            ok=False,
            action_id="toggle_startup_item",
            message=f"Failed to toggle startup item '{name}': {exc}",
        )
