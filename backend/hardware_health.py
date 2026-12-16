from datetime import datetime, timezone
import json
import subprocess

from .models import (
    BatteryHealth,
    HardwareHealthSnapshot,
    StorageHealthItem,
    ThermalSensorReading,
)
from .telemetry import collector


def _read_cpu_thermal() -> ThermalSensorReading:
    """Attempts real Windows WMI thermal sensor acquisition (LibreHardwareMonitor/OpenHardwareMonitor or ACPI ThermalZone).
    Never invents fake temperatures if firmware/driver blocks reading."""
    try:
        ps = (
            "$temp = $null; $src = ''; "
            "try { $lhm = Get-CimInstance -Namespace root/LibreHardwareMonitor -ClassName Sensor -ErrorAction Stop | Where-Object { $_.SensorType -eq 'Temperature' -and $_.Name -match 'CPU|Package|Tctl' } | Select-Object -First 1 Value; if ($lhm) { $temp = [double]$lhm.Value; $src = 'LibreHardwareMonitor' } } catch {}; "
            "if ($null -eq $temp) { try { $ohm = Get-CimInstance -Namespace root/OpenHardwareMonitor -ClassName Sensor -ErrorAction Stop | Where-Object { $_.SensorType -eq 'Temperature' -and $_.Name -match 'CPU|Package' } | Select-Object -First 1 Value; if ($ohm) { $temp = [double]$ohm.Value; $src = 'OpenHardwareMonitor' } } catch {} }; "
            "if ($null -eq $temp) { try { $tz = Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature -ErrorAction Stop | Select-Object -First 1 CurrentTemperature; if ($tz -and $tz.CurrentTemperature -gt 2000) { $temp = [math]::Round(($tz.CurrentTemperature / 10.0) - 273.15, 1); $src = 'ACPI ThermalZone' } } catch {} }; "
            "[PSCustomObject]@{ temp = $temp; src = $src } | ConvertTo-Json -Compress"
        )
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3.5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode == 0 and res.stdout.strip():
            data = json.loads(res.stdout)
            tval = data.get("temp")
            if isinstance(tval, (int, float)) and 10.0 <= float(tval) <= 125.0:
                return ThermalSensorReading(
                    label="CPU Package / Thermal Zone",
                    value_c=round(float(tval), 1),
                    source="sensor",
                    note=f"Live hardware reading via {data.get('src')}.",
                )
    except Exception:
        pass
    return ThermalSensorReading(
        label="CPU Package Thermal Sensor",
        value_c=None,
        source="unavailable",
        note="Windows blocked direct MSR/ACPI thermal read without ring0 driver (run LibreHardwareMonitor or launch elevated for sensor access).",
    )


def _read_battery_health() -> BatteryHealth:
    try:
        ps = (
            "$b = Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue | Select-Object -First 1 EstimatedChargeRemaining, BatteryStatus; "
            "$full = $null; $design = $null; "
            "try { $fc = Get-CimInstance -Namespace root/wmi -ClassName BatteryFullChargedCapacity -ErrorAction Stop | Select-Object -First 1 FullChargedCapacity; $full = [int]$fc.FullChargedCapacity } catch {}; "
            "try { $sd = Get-CimInstance -Namespace root/wmi -ClassName BatteryStaticData -ErrorAction Stop | Select-Object -First 1 DesignedCapacity; $design = [int]$sd.DesignedCapacity } catch {}; "
            "[PSCustomObject]@{ present = ($null -ne $b); pct = $b.EstimatedChargeRemaining; status = $b.BatteryStatus; full = $full; design = $design } | ConvertTo-Json -Compress"
        )
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3.5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode == 0 and res.stdout.strip():
            d = json.loads(res.stdout)
            if not d.get("present"):
                return BatteryHealth(present=False, status="AC / Desktop (no battery)")
            pct = int(d["pct"]) if d.get("pct") is not None else None
            st_code = int(d.get("status") or 0)
            plugged = st_code in (2, 6, 7, 8, 9)
            full = d.get("full")
            design = d.get("design")
            wear = None
            if isinstance(full, int) and isinstance(design, int) and design > 0 and full <= design * 1.1:
                wear = round(max(0.0, (1.0 - (full / design)) * 100.0), 1)
            return BatteryHealth(
                present=True,
                charge_percent=pct,
                plugged_in=plugged,
                status="Charging / AC" if plugged else "Discharging on Battery",
                wear_percent=wear,
                design_capacity_mwh=design,
                full_charge_capacity_mwh=full,
            )
    except Exception:
        pass
    return BatteryHealth(present=False, status="Unavailable")


def _read_storage_health() -> list[StorageHealthItem]:
    items: list[StorageHealthItem] = []
    try:
        ps = (
            "Get-PhysicalDisk | ForEach-Object { "
            "$rel = $_ | Get-StorageReliabilityCounter -ErrorAction SilentlyContinue; "
            "[PSCustomObject]@{ name = $_.FriendlyName; media = [string]$_.MediaType; health = [string]$_.HealthStatus; "
            "temp = $rel.Temperature; wear = $rel.Wear; errors = $rel.ReadErrorsUncorrected } } | ConvertTo-Json -Compress"
        )
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=4.5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode == 0 and res.stdout.strip():
            raw = json.loads(res.stdout)
            if isinstance(raw, dict):
                raw = [raw]
            for d in raw:
                items.append(
                    StorageHealthItem(
                        friendly_name=str(d.get("name") or "Physical Disk"),
                        media_type=str(d.get("media") or "Unknown"),
                        health_status=str(d.get("health") or "Healthy"),
                        temperature_c=float(d["temp"]) if isinstance(d.get("temp"), (int, float)) else None,
                        wear_percent=float(d["wear"]) if isinstance(d.get("wear"), (int, float)) else None,
                        read_errors_uncorrected=int(d["errors"]) if isinstance(d.get("errors"), (int, float)) else None,
                    )
                )
    except Exception:
        pass
    return items


def collect_hardware_health() -> HardwareHealthSnapshot:
    snap = collector.get_latest()
    cpu_therm = _read_cpu_thermal()
    batt = _read_battery_health()
    drives = _read_storage_health()

    if snap.gpus:
        g = snap.gpus[0]
        t_str = f"{g.temperature_c:.0f}°C" if g.temperature_c is not None else "temp unavailable"
        p_str = f"{g.power_draw_w:.0f}W" if g.power_draw_w is not None else "power N/A"
        gpu_summary = f"{g.name} · {g.utilization_percent:.0f}% util · {t_str} · {p_str}"
    else:
        gpu_summary = "No active GPU telemetry adapter reported."

    notes: list[str] = []
    if cpu_therm.source == "unavailable":
        notes.append("CPU thermal sensor is unavailable without a kernel sensor driver; GPU & NVMe sensors are queried directly.")
    for drv in drives:
        if drv.temperature_c is not None and drv.temperature_c >= 65:
            notes.append(f"Drive '{drv.friendly_name}' is warm at {drv.temperature_c:.0f}°C.")
    if batt.present and batt.wear_percent is not None and batt.wear_percent >= 25:
        notes.append(f"Laptop battery wear is {batt.wear_percent:.1f}% ({batt.full_charge_capacity_mwh}/{batt.design_capacity_mwh} mWh).")

    return HardwareHealthSnapshot(
        collected_at=datetime.now(timezone.utc).isoformat(),
        cpu_thermal=cpu_therm,
        battery=batt,
        storage_drives=drives,
        gpu_vendor_summary=gpu_summary,
        notes=notes,
    )
