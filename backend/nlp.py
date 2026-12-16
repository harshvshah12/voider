import base64
import json
import re
import time
from typing import Any, Optional
import uuid

import httpx

from .auditor import audit_pc_settings, scan_windows_event_logs
from .config import MODE_PROFILES, get_gemini_api_key, get_gemini_model
from .db import log_command
from .models import ActionPlan, ActionPlanItem, ChatTurn, DiagnosisFinding, NlpResponse
from .optimizer import get_defender_status, scan_cleanable_caches
from .report import generate_system_report
from .telemetry import collector


ALLOWLISTED_ACTIONS = {
    "trim_working_sets",
    "flush_standby_list",
    "clean_caches",
    "set_power_plan",
    "activate_profile",
    "enable_eco_qos",
    "flush_dns",
    "enable_game_mode",
    "defender_quick_scan",
    "defender_full_scan",
    "defender_status",
    "defender_update_signatures",
    "close_app",
    "open_windows_page",
}

ACTION_SAFETY_META: dict[str, dict[str, Any]] = {
    "trim_working_sets": {
        "scope": "Idle non-foreground user processes (foreground, active CPU, OS & whitelisted apps untouched)",
        "reversible": False,
        "reversibility": "rebuildable",
        "requires_restart": False,
        "risk_level": "low",
    },
    "flush_standby_list": {
        "scope": "Windows Standby & Modified Memory Page Lists (Win32 NtSetSystemInformation)",
        "reversible": False,
        "reversibility": "rebuildable",
        "requires_restart": False,
        "risk_level": "low",
    },
    "clean_caches": {
        "scope": "Temporary files, shader caches, or browser/dev caches (cookies, logins & projects untouched)",
        "reversible": False,
        "reversibility": "rebuildable",
        "requires_restart": False,
        "risk_level": "low",
    },
    "set_power_plan": {
        "scope": "Windows Active Power Scheme (powercfg /setactive)",
        "reversible": True,
        "reversibility": "reversible",
        "requires_restart": False,
        "risk_level": "low",
    },
    "activate_profile": {
        "scope": "Power plan + background EcoQoS throttling + idle RAM trimming (saves pre-session state)",
        "reversible": True,
        "reversibility": "reversible",
        "requires_restart": False,
        "risk_level": "low",
    },
    "enable_eco_qos": {
        "scope": "Non-foreground target background process priority & EcoQoS efficiency mode",
        "reversible": True,
        "reversibility": "reversible",
        "requires_restart": False,
        "risk_level": "low",
    },
    "flush_dns": {
        "scope": "Windows local DNS resolver cache (ipconfig /flushdns)",
        "reversible": False,
        "reversibility": "rebuildable",
        "requires_restart": False,
        "risk_level": "low",
    },
    "enable_game_mode": {
        "scope": "HKCU\\Software\\Microsoft\\GameBar\\AutoGameModeEnabled",
        "reversible": True,
        "reversibility": "reversible",
        "requires_restart": False,
        "risk_level": "low",
    },
    "defender_quick_scan": {
        "scope": "Windows Defender MpCmdRun.exe -Scan -ScanType 1 (read-only threat scan)",
        "reversible": True,
        "reversibility": "read_only",
        "requires_restart": False,
        "risk_level": "read_only",
    },
    "defender_full_scan": {
        "scope": "Windows Defender MpCmdRun.exe -Scan -ScanType 2 (full drive scan)",
        "reversible": True,
        "reversibility": "read_only",
        "requires_restart": False,
        "risk_level": "read_only",
    },
    "defender_status": {
        "scope": "Read-only query of Windows Defender protection state",
        "reversible": True,
        "reversibility": "read_only",
        "requires_restart": False,
        "risk_level": "read_only",
    },
    "defender_update_signatures": {
        "scope": "Windows Defender MpCmdRun.exe -SignatureUpdate",
        "reversible": False,
        "reversibility": "irreversible",
        "requires_restart": False,
        "risk_level": "low",
    },
    "close_app": {
        "scope": "Sends WM_CLOSE graceful close signal first; force-terminate only if confirmed",
        "reversible": False,
        "reversibility": "irreversible",
        "requires_restart": False,
        "risk_level": "medium",
    },
    "open_windows_page": {
        "scope": "Launches built-in Windows Settings / Control Panel page (no changes made)",
        "reversible": True,
        "reversibility": "read_only",
        "requires_restart": False,
        "risk_level": "read_only",
    },
}


def _enrich_item_safety(item: ActionPlanItem) -> ActionPlanItem:
    meta = ACTION_SAFETY_META.get(item.action_id, {})
    if not item.scope:
        item.scope = meta.get("scope", "Scoped Windows operation")
    item.reversible = meta.get("reversible", item.reversible)
    item.reversibility = meta.get("reversibility", "reversible" if item.reversible else "irreversible")
    item.requires_restart = meta.get("requires_restart", item.requires_restart)
    item.risk_level = meta.get("risk_level", item.risk_level)
    return item


def _build_action_plan(
    title: str,
    summary: str,
    items: list[ActionPlanItem],
    allow_auto: bool = False,
) -> ActionPlan:
    # Zero silent mutations: every system-changing plan requires explicit user acceptance.
    enriched = [_enrich_item_safety(i) for i in items]
    requires_elev = any(i.safety == "elevated" for i in enriched)
    return ActionPlan(
        plan_id=f"plan_{uuid.uuid4().hex[:8]}",
        title=title,
        summary=summary,
        requires_confirmation=True,
        requires_elevation=requires_elev,
        auto_execute=False,
        items=enriched,
    )


def _build_compact_digest() -> dict[str, Any]:
    snap = collector.get_latest()
    ring = collector.get_flight_recorder(minutes=2)
    logs = scan_windows_event_logs(hours=24, max_events_per_channel=100)
    caches = scan_cleanable_caches()
    settings = audit_pc_settings()
    defender = get_defender_status()

    peak_cpu_pt = max(ring, key=lambda p: p.cpu_percent, default=None)
    peak_disk_pt = max(ring, key=lambda p: p.disk_io_mbps, default=None)

    return {
        "cpu": {
            "usage_percent": snap.cpu.usage_percent,
            "freq_mhz": snap.cpu.freq_current_mhz,
            "cores": snap.cpu.cores_logical,
        },
        "memory": {
            "used_gb": snap.memory.used_gb,
            "total_gb": snap.memory.total_gb,
            "available_gb": snap.memory.available_gb,
            "usage_percent": snap.memory.usage_percent,
            "standby_gb": snap.memory.standby_gb,
            "commit_percent": snap.memory.commit_percent,
        },
        "gpus": [
            {
                "name": g.name,
                "util_percent": g.utilization_percent,
                "vram_used_mb": g.vram_used_mb,
                "vram_total_mb": g.vram_total_mb,
                "temp_c": g.temperature_c,
                "top_vram_procs": [
                    {"name": p.name, "vram_mb": p.vram_mb} for p in g.processes[:6]
                ],
            }
            for g in snap.gpus
        ],
        "top_processes": [
            {
                "name": p.name,
                "count": p.process_count,
                "cpu_percent": p.cpu_percent,
                "ram_mb": p.ram_mb,
                "vram_mb": p.vram_mb,
                "protected": p.is_protected,
                "whitelisted": p.is_whitelisted,
            }
            for p in snap.top_processes[:12]
        ],
        "recent_2m_peaks": {
            "peak_cpu_percent": peak_cpu_pt.cpu_percent if peak_cpu_pt else snap.cpu.usage_percent,
            "peak_cpu_process": peak_cpu_pt.top_cpu_process if peak_cpu_pt else "None",
            "peak_disk_mbps": peak_disk_pt.disk_io_mbps if peak_disk_pt else 0.0,
        },
        "caches_mb": {
            "tier1_safe_mb": caches.tier1_mb,
            "tier2_rebuildable_mb": caches.tier2_mb,
            "tier3_review_mb": caches.tier3_mb,
            "targets": [{"id": t.id, "name": t.name, "size_mb": t.size_mb, "tier": t.tier} for t in caches.targets[:10]],
        },
        "defender": defender.model_dump(),
        "event_logs": {
            "critical": logs.critical_count,
            "errors": logs.error_count,
            "top_entries": [
                {"title": e.plain_title, "count": e.count, "diagnosis": e.diagnosis}
                for e in logs.entries[:5]
            ],
        },
        "power_plan": settings.power_plan,
        "available_profiles": list(MODE_PROFILES.keys()),
    }


def _try_fast_path(query: str) -> Optional[NlpResponse]:
    q = " ".join(query.lower().strip().split())
    if not q:
        return None

    snap = collector.get_latest()

    is_why_question = any(w in q for w in ("why", "what caused", "what happened", "explain", "crash", "error", "slow"))
    if not is_why_question:
        # 1. Windows Defender Scans & Security Status
        if any(k in q for k in ("defender", "virus", "antivirus", "malware", "threat")):
            if "full" in q:
                plan = _build_action_plan(
                    "Windows Defender Full Scan",
                    "Runs a comprehensive system scan across all drives (may take 30+ minutes).",
                    [
                        ActionPlanItem(
                            action_id="defender_full_scan",
                            label="Start Windows Defender Full Scan",
                            description="Launches MpCmdRun.exe -Scan -ScanType 2 in the background.",
                            safety="confirm",
                            estimated_impact="Deep security scan",
                        )
                    ],
                    allow_auto=False,
                )
                return NlpResponse(
                    source="fast_path",
                    transcript=query,
                    answer="Full scans take significant time. Confirm below to start a Windows Defender Full Scan.",
                    intent="defender_full_scan",
                    action_plan=plan,
                    latency_ms=8,
                )
            if "update" in q or "signature" in q or "definition" in q:
                plan = _build_action_plan(
                    "Update Windows Defender Signatures",
                    "Fetches the latest security intelligence definitions via MpCmdRun.",
                    [
                        ActionPlanItem(
                            action_id="defender_update_signatures",
                            label="Update Defender Definitions",
                            description="Runs MpCmdRun.exe -SignatureUpdate cleanly.",
                            safety="safe",
                            estimated_impact="Latest threat definitions",
                        )
                    ],
                    allow_auto=True,
                )
                return NlpResponse(
                    source="fast_path",
                    transcript=query,
                    answer="Updating Windows Defender security definitions now.",
                    intent="defender_update_signatures",
                    action_plan=plan,
                    latency_ms=6,
                )
            if "scan" in q or "run" in q or "quick" in q:
                plan = _build_action_plan(
                    "Windows Defender Quick Scan",
                    "Scans active memory, startup paths, and critical system folders via MpCmdRun.",
                    [
                        ActionPlanItem(
                            action_id="defender_quick_scan",
                            label="Run Windows Defender Quick Scan",
                            description="Starts MpCmdRun.exe -Scan -ScanType 1 safely in the background.",
                            safety="safe",
                            estimated_impact="Active threat check",
                        )
                    ],
                    allow_auto=True,
                )
                return NlpResponse(
                    source="fast_path",
                    transcript=query,
                    answer="Starting a Windows Defender Quick Scan in the background.",
                    intent="defender_quick_scan",
                    action_plan=plan,
                    latency_ms=6,
                )
            if "open" in q or "show" in q:
                plan = _build_action_plan(
                    "Open Windows Security",
                    "Opens the Windows Security / Defender dashboard.",
                    [
                        ActionPlanItem(
                            action_id="open_windows_page",
                            label="Open Windows Security",
                            description="Launches ms-settings:windowsdefender.",
                            safety="safe",
                            estimated_impact="Opens Settings UI",
                            params={"page": "windowsdefender"},
                        )
                    ],
                    allow_auto=True,
                )
                return NlpResponse(
                    source="fast_path",
                    transcript=query,
                    answer="Opening Windows Security settings.",
                    intent="open_windows_page",
                    action_plan=plan,
                    latency_ms=5,
                )

        # 2. RAM & Memory Clearing
        if ("ram" in q or "memory" in q or "standby" in q) and any(
            v in q for v in ("clear", "free", "clean", "optimize", "flush", "purge", "trim")
        ):
            items = [
                ActionPlanItem(
                    action_id="trim_working_sets",
                    label="Trim Idle Working Sets",
                    description="Pages idle background app memory while protecting Windows & your dev tools.",
                    safety="safe",
                    estimated_impact=f"~{max(180, int(snap.memory.standby_gb * 320))} MB",
                )
            ]
            wants_standby = "standby" in q or "all" in q or "deep" in q
            if wants_standby:
                items.append(
                    ActionPlanItem(
                        action_id="flush_standby_list",
                        label="Purge Standby Memory List",
                        description="Clears Windows Standby & Modified page lists via Win32 NtSetSystemInformation.",
                        safety="elevated" if not snap.is_admin else "safe",
                        estimated_impact=f"Up to {snap.memory.standby_gb:.1f} GB standby",
                    )
                )
            plan = _build_action_plan(
                "RAM & Memory Reclamation Plan",
                f"Current RAM: {snap.memory.used_gb:.1f}/{snap.memory.total_gb:.1f} GB ({snap.memory.usage_percent}%), Standby: {snap.memory.standby_gb:.1f} GB.",
                items,
                allow_auto=not (wants_standby and not snap.is_admin),
            )
            return NlpResponse(
                source="fast_path",
                transcript=query,
                answer=(
                    f"Trimming idle background RAM now (Commit {snap.memory.commit_percent}%, Standby {snap.memory.standby_gb:.1f} GB)."
                    if plan.auto_execute
                    else f"Prepared RAM + Standby purge plan. Current Commit is {snap.memory.commit_percent}% with {snap.memory.standby_gb:.1f} GB in Standby."
                ),
                intent="ram_optimize",
                action_plan=plan,
                latency_ms=8,
            )

        # 3. Temp & Cache Cleanup (Selective or Full Tier 1+2)
        if ("cache" in q or "temp" in q or "junk" in q or "disk space" in q) and any(
            v in q for v in ("clear", "clean", "free", "delete", "purge", "remove")
        ):
            category = "all_safe"
            if "temp" in q and "cache" not in q:
                category = "temp"
            elif "browser" in q or "chrome" in q or "brave" in q or "edge" in q:
                category = "browser"
            elif "shader" in q or "nvidia" in q or "directx" in q:
                category = "shaders"
            elif "pip" in q or "npm" in q or "uv" in q or "dev" in q:
                category = "dev"

            caches = scan_cleanable_caches()
            cat_map = {
                "temp": {"user_temp", "windows_temp", "wer_dumps"},
                "browser": {"chrome_cache", "edge_cache", "brave_cache"},
                "shaders": {"dx_shader", "nvidia_dxcache", "nvidia_glcache"},
                "dev": {"pip_cache", "uv_cache", "npm_cache"},
            }
            if category in cat_map:
                est_mb = round(sum(t.size_mb for t in caches.targets if t.id in cat_map[category]), 1)
                label = f"Clean {category.title()} Caches"
            else:
                est_mb = round(caches.tier1_mb + caches.tier2_mb, 1)
                label = "Clean Safe Temp & Caches"

            plan = _build_action_plan(
                label,
                f"Detected {est_mb:.1f} MB across safe {category} targets (logins & projects untouched).",
                [
                    ActionPlanItem(
                        action_id="clean_caches",
                        label=label,
                        description="Purges selected disposable Temp/Cache folders while keeping cookies, logins, and workspaces safe.",
                        safety="safe",
                        estimated_impact=f"{est_mb:.1f} MB disk freed",
                        params={"category": category, "max_tier": 2},
                    )
                ],
                allow_auto=True,
            )
            return NlpResponse(
                source="fast_path",
                transcript=query,
                answer=f"Clearing {est_mb:.1f} MB of safe {category.replace('_', ' ')} files.",
                intent="clean_caches",
                action_plan=plan,
                latency_ms=20,
            )

        # 4. Mode Profiles
        if any(p in q for p in ("gaming mode", "game mode", "prep for gaming", "local ai", "max vram", "ai mode", "work mode", "focus mode")):
            prof_id = "gaming" if "gam" in q else ("max_vram" if ("ai" in q or "vram" in q) else "work")
            prof = MODE_PROFILES[prof_id]
            plan = _build_action_plan(
                f"Activate {prof['name']}",
                prof["description"],
                [
                    ActionPlanItem(
                        action_id="activate_profile",
                        label=f"Switch to {prof['name']}",
                        description=prof["description"],
                        safety="safe",
                        estimated_impact="Power + EcoQoS + RAM optimization",
                        params={"profile_id": prof_id},
                    )
                ],
                allow_auto=True,
            )
            return NlpResponse(
                source="fast_path",
                transcript=query,
                answer=f"Activating {prof['name']} across power, EcoQoS, and RAM.",
                intent="activate_profile",
                action_plan=plan,
                latency_ms=6,
            )

        # 5. Open Windows tools/settings
        if q.startswith("open "):
            page_map = {
                "task manager": "taskmgr",
                "event viewer": "eventvwr",
                "resource monitor": "resmon",
                "windows update": "windowsupdate",
                "storage": "storagesense",
                "power": "powersleep",
                "display": "display",
                "startup": "startup",
                "security": "windowsdefender",
                "defender": "windowsdefender",
            }
            for kw, page in page_map.items():
                if kw in q:
                    plan = _build_action_plan(
                        f"Open {kw.title()}",
                        "Launches built-in Windows utility.",
                        [
                            ActionPlanItem(
                                action_id="open_windows_page",
                                label=f"Open {kw.title()}",
                                description=f"Opens Windows {kw}.",
                                safety="safe",
                                estimated_impact="Launches UI",
                                params={"page": page},
                            )
                        ],
                        allow_auto=True,
                    )
                    return NlpResponse(
                        source="fast_path",
                        transcript=query,
                        answer=f"Opening {kw.title()}.",
                        intent="open_windows_page",
                        action_plan=plan,
                        latency_ms=5,
                    )

        # 6. Health Report
        if any(p in q for p in ("health report", "system report", "full report", "vitality score", "analyze my pc", "scan my pc")):
            report = generate_system_report()
            return NlpResponse(
                source="fast_path",
                transcript=query,
                answer=f"System Vitality Score is {report.vitality_score}/100 (Grade {report.grade}). {report.top_bottlenecks[0]}",
                intent="generate_report",
                immediate_data={"report_id": report.id, "vitality_score": report.vitality_score, "grade": report.grade},
                latency_ms=45,
            )

        # 7. Flush DNS
        if any(p in q for p in ("flush dns", "clear dns", "reset dns")):
            plan = _build_action_plan(
                "Flush Windows DNS Cache",
                "Clears the local Windows DNS resolver cache.",
                [
                    ActionPlanItem(
                        action_id="flush_dns",
                        label="Flush DNS Resolver Cache",
                        description="Runs ipconfig /flushdns cleanly.",
                        safety="elevated" if not snap.is_admin else "safe",
                        estimated_impact="Fresh DNS resolution",
                    )
                ],
                allow_auto=snap.is_admin,
            )
            return NlpResponse(
                source="fast_path",
                transcript=query,
                answer="Ready to flush the Windows DNS resolver cache.",
                intent="flush_dns",
                action_plan=plan,
                latency_ms=5,
            )

        # 8. Available Optimizations Check
        if any(
            p in q
            for p in (
                "available optimization",
                "available optimizations",
                "recommended optimization",
                "recommended optimizations",
                "show optimizations",
            )
        ):
            digest = _build_compact_digest()
            ans, findings, recs = _diagnose_from_digest("slow lag disk clean game", digest)
            existing_ids = {r.action_id for r in recs}
            if "trim_working_sets" not in existing_ids:
                recs.append(
                    ActionPlanItem(
                        action_id="trim_working_sets",
                        label="Trim Idle Background RAM",
                        description="Pages idle background app memory while keeping active and system processes untouched.",
                        safety="safe",
                        estimated_impact=f"~{max(120, int(snap.memory.standby_gb * 260))} MB",
                    )
                )
            if "flush_dns" not in existing_ids:
                recs.append(
                    ActionPlanItem(
                        action_id="flush_dns",
                        label="Flush DNS Resolver Cache",
                        description="Refreshes local Windows DNS resolver entries cleanly.",
                        safety="elevated" if not snap.is_admin else "safe",
                        estimated_impact="Fresh DNS cache",
                    )
                )
            plan = _build_action_plan(
                "Available System Optimizations",
                "Select the optimizations you want to allow, then click Accept & Run.",
                recs,
                allow_auto=False,
            )
            return NlpResponse(
                source="fast_path",
                transcript=query,
                answer=f"I scanned your system and prepared {len(recs)} available optimization(s) for review. {ans}",
                intent="available_optimizations",
                findings=findings,
                action_plan=plan,
                latency_ms=35,
            )

    return None


def _parse_gemini_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


def _diagnose_from_digest(query: str, digest: dict[str, Any]) -> tuple[str, list[DiagnosisFinding], list[ActionPlanItem]]:
    """Read-only diagnostic analyzer that inspects live telemetry, logs, caches, and settings
    and produces plain-English findings + safe, reversible recommendations."""
    q = (query or "").lower()
    cpu = digest["cpu"]
    mem = digest["memory"]
    gpus = digest.get("gpus", [])
    top_procs = digest.get("top_processes", [])
    caches = digest.get("caches_mb", {})
    logs = digest.get("event_logs", {})
    power_plan = digest.get("power_plan", "Balanced")

    findings: list[DiagnosisFinding] = []
    recs: list[ActionPlanItem] = []

    mem_pct = float(mem.get("usage_percent", 0))
    standby_gb = float(mem.get("standby_gb", 0))
    commit_pct = float(mem.get("commit_percent", 0))
    cpu_pct = float(cpu.get("usage_percent", 0))
    safe_cache_mb = float(caches.get("tier1_safe_mb", 0)) + float(caches.get("tier2_rebuildable_mb", 0))

    findings.append(
        DiagnosisFinding(
            label="Memory",
            value=f"{mem_pct:.0f}% used ({mem.get('used_gb')}/{mem.get('total_gb')} GB), Standby {standby_gb:.1f} GB",
            severity="critical" if mem_pct >= 85 else ("warning" if mem_pct >= 72 else "ok"),
        )
    )
    findings.append(
        DiagnosisFinding(
            label="CPU",
            value=f"{cpu_pct:.0f}% @ {cpu.get('freq_current_mhz', cpu.get('freq_mhz', 0)):.0f} MHz",
            severity="critical" if cpu_pct >= 88 else ("warning" if cpu_pct >= 65 else "ok"),
        )
    )
    if gpus:
        g0 = gpus[0]
        findings.append(
            DiagnosisFinding(
                label="GPU",
                value=f"{g0['name']}: {g0['util_percent']:.0f}% util, {g0['vram_used_mb']:.0f}/{g0['vram_total_mb']:.0f} MB VRAM",
                severity="warning" if g0.get("temp_c") and g0["temp_c"] >= 82 else "ok",
            )
        )
    if safe_cache_mb > 50:
        findings.append(
            DiagnosisFinding(
                label="Cleanable Caches",
                value=f"{safe_cache_mb:.0f} MB safe Tier 1+2",
                severity="warning" if safe_cache_mb > 1000 else "ok",
            )
        )
    if logs.get("critical", 0) or logs.get("errors", 0):
        findings.append(
            DiagnosisFinding(
                label="Event Viewer (24h)",
                value=f"{logs.get('critical', 0)} critical, {logs.get('errors', 0)} errors",
                severity="critical" if logs.get("critical", 0) > 0 else "warning",
            )
        )

    # Targeted recommendations based on observed bottlenecks and user's stated problem
    if mem_pct >= 68 or standby_gb >= 2.0 or any(w in q for w in ("slow", "lag", "ram", "memory", "freeze", "stutter")):
        recs.append(
            ActionPlanItem(
                action_id="trim_working_sets",
                label="Trim Idle Background RAM",
                description="Safely pages idle background app memory without touching protected OS or whitelisted dev tools.",
                safety="safe",
                estimated_impact=f"~{max(180, int(standby_gb * 320))} MB freed",
            )
        )

    if safe_cache_mb >= 100 or any(w in q for w in ("disk", "space", "storage", "full", "cache", "temp", "clean")):
        recs.append(
            ActionPlanItem(
                action_id="clean_caches",
                label="Clean Safe Temp & Rebuildable Caches",
                description=f"Removes {safe_cache_mb:.0f} MB of temp files and shader/browser caches; logins & projects stay untouched.",
                safety="safe",
                estimated_impact=f"{safe_cache_mb:.0f} MB disk freed",
                params={"category": "all_safe", "max_tier": 2},
            )
        )

    non_protected = [p for p in top_procs if not p.get("protected") and not p.get("whitelisted") and p.get("ram_mb", 0) > 350]
    if non_protected and any(w in q for w in ("slow", "lag", "stutter", "fan", "hot", "cpu", "ram", "game", "fps", "vram")):
        top_hog = non_protected[0]
        recs.append(
            ActionPlanItem(
                action_id="enable_eco_qos",
                label=f"Throttle {top_hog['name']} with EcoQoS",
                description=f"{top_hog['name']} is using {top_hog['ram_mb']:.0f} MB RAM across {top_hog['count']} processes. EcoQoS lowers background CPU/power draw.",
                safety="safe",
                estimated_impact="Lower CPU & thermals",
                params={"process_name": top_hog["name"], "enable": True},
            )
        )

    if ("game" in q or "fps" in q or "stutter" in q) and "high" not in power_plan.lower():
        recs.append(
            ActionPlanItem(
                action_id="activate_profile",
                label="Activate Gaming Mode",
                description="Switches to High Performance power, enables Windows Game Mode, and trims background RAM.",
                safety="safe",
                estimated_impact="Lower frame-time spikes",
                params={"profile_id": "gaming"},
            )
        )
    elif ("ai" in q or "vram" in q or "ollama" in q or "model" in q) and gpus:
        recs.append(
            ActionPlanItem(
                action_id="activate_profile",
                label="Activate Max-VRAM Local AI Mode",
                description="Throttles background GPU/Electron apps and reclaims RAM/VRAM for local AI workloads.",
                safety="safe",
                estimated_impact="Maximizes free VRAM",
                params={"profile_id": "max_vram"},
            )
        )

    if not recs:
        recs.append(
            ActionPlanItem(
                action_id="trim_working_sets",
                label="Run Gentle RAM Working-Set Trim",
                description="Reclaims idle background memory while leaving active apps responsive.",
                safety="safe",
                estimated_impact="Smoother multitasking",
            )
        )

    top_proc = top_procs[0] if top_procs else {"name": "None", "ram_mb": 0}
    causes: list[str] = []
    if mem_pct >= 75:
        causes.append(f"RAM is elevated at {mem_pct:.0f}% (Commit {commit_pct:.0f}%, Standby {standby_gb:.1f} GB)")
    if cpu_pct >= 65:
        causes.append(f"CPU load is {cpu_pct:.0f}% (peak {digest.get('recent_2m_peaks', {}).get('peak_cpu_process', top_proc['name'])})")
    if safe_cache_mb >= 300:
        causes.append(f"{safe_cache_mb:.0f} MB of safe temp/cache files are sitting on disk")
    if logs.get("errors", 0) or logs.get("critical", 0):
        top_err = logs.get("top_entries", [{}])[0].get("title", "recent Windows errors")
        causes.append(f"Event Viewer logged {logs.get('critical', 0)} critical / {logs.get('errors', 0)} error events ({top_err})")
    if not causes:
        causes.append(
            f"System is healthy overall (CPU {cpu_pct:.0f}%, RAM {mem_pct:.0f}%, top group {top_proc['name']} at {top_proc['ram_mb']:.0f} MB)"
        )

    answer = (
        "Here is what I found on your PC right now: "
        + "; ".join(causes)
        + ". Review the recommended fixes below and click Confirm & Run if you want me to apply them."
    )
    return answer, findings, recs


def _sanitize_error_text(text: str) -> str:
    return re.sub(r"([?&]key=)[^&\s'\"()]+", r"\1[REDACTED]", text)


def _format_voice_error(exc: Exception) -> str:
    if isinstance(exc, httpx.TimeoutException):
        return "Gemini API timed out while transcribing audio"
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code if exc.response is not None else "error"
        if code == 503:
            return "Gemini API is temporarily overloaded (HTTP 503)"
        if code == 429:
            return "Gemini API rate limit reached (HTTP 429)"
        return f"Gemini API returned HTTP {code}"
    return _sanitize_error_text(str(exc))


def _build_gen_config(model: str, response_schema: dict[str, Any]) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "responseMimeType": "application/json",
        "responseSchema": response_schema,
    }
    if any(ver in model for ver in ("3.6", "3.7", "3.8")):
        cfg["thinkingConfig"] = {"thinkingLevel": "LOW"}
    else:
        cfg["temperature"] = 0.15
    return cfg


async def _query_gemini(
    query: Optional[str],
    audio_bytes: Optional[bytes],
    mime_type: str,
    digest: dict[str, Any],
    history: Optional[list[ChatTurn]] = None,
) -> NlpResponse:
    t0 = time.monotonic()
    system_prompt = (
        "You are Voider, a calm, safety-first Windows PC diagnostician and voice assistant. "
        "The user may explain a PC problem (slow, lagging, overheating, low disk space, crashing, gaming stutter). "
        "You ONLY cite verified telemetry from LIVE_SYSTEM_DIGEST—never invent numbers or processes. "
        "1) Diagnose the root cause in plain English in 'answer' (2-3 crisp sentences). "
        "2) Propose targeted, safe, allowlisted recommendations in 'actions' so the user can review and accept them. "
        "3) ALWAYS set auto_execute=false so nothing runs without explicit user approval. "
        "Allowed action_ids: "
        "trim_working_sets, flush_standby_list, "
        "clean_caches (params: {category: 'temp'|'browser'|'shaders'|'dev'|'all_safe', max_tier: 2}), "
        "defender_quick_scan, defender_full_scan, defender_status, defender_update_signatures, "
        "set_power_plan (params: {plan: 'balanced'|'high_performance'|'power_saver'}), "
        "activate_profile (params: {profile_id: 'work'|'gaming'|'max_vram'}), "
        "enable_eco_qos (params: {process_name: string, enable: true}), "
        "close_app (params: {process_name: string} -- ONLY if user explicitly asked to close/kill a non-system app; set safety='confirm'), "
        "open_windows_page (params: {page: 'windowsdefender'|'windowsupdate'|'storagesense'|'powersleep'|'display'|'startup'|'taskmgr'|'eventvwr'|'resmon'}), "
        "flush_dns, enable_game_mode. "
        "Return strict JSON matching the schema."
    )

    parts: list[dict[str, Any]] = [
        {"text": f"LIVE_SYSTEM_DIGEST:\n{json.dumps(digest)}"},
    ]
    if history:
        hist_text = "\n".join(f"{t.role.upper()}: {t.text}" for t in history[-6:])
        parts.append({"text": f"CONVERSATION_HISTORY:\n{hist_text}"})

    if audio_bytes is not None:
        parts.append(
            {
                "inlineData": {
                    "mimeType": mime_type or "audio/webm",
                    "data": base64.b64encode(audio_bytes).decode("ascii"),
                }
            }
        )
        parts.append(
            {
                "text": "Transcribe the spoken user problem or command accurately into 'transcript', analyze it using LIVE_SYSTEM_DIGEST, and return plain-English diagnosis + recommended allowlisted actions."
            }
        )
    else:
        parts.append({"text": f"USER_MESSAGE: {query or ''}"})

    model = get_gemini_model()
    response_schema: dict[str, Any] = {
        "type": "OBJECT",
        "properties": {
            "transcript": {"type": "STRING"},
            "answer": {"type": "STRING"},
            "intent": {"type": "STRING"},
            "auto_execute": {"type": "BOOLEAN"},
            "actions": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "action_id": {"type": "STRING"},
                        "label": {"type": "STRING"},
                        "description": {"type": "STRING"},
                        "safety": {"type": "STRING"},
                        "estimated_impact": {"type": "STRING"},
                        "params_json": {"type": "STRING"},
                    },
                    "required": ["action_id", "label", "description", "safety", "estimated_impact"],
                },
            },
        },
        "required": ["transcript", "answer", "intent", "auto_execute", "actions"],
    }

    candidates = [model]
    for fallback_model in ("gemini-3-flash-preview", "gemini-flash-lite-latest", "gemini-flash-latest"):
        if fallback_model not in candidates:
            candidates.append(fallback_model)

    api_key = get_gemini_api_key()
    headers = {"x-goog-api-key": api_key}
    body: dict[str, Any] | None = None
    last_exc: Exception | None = None

    for idx, candidate in enumerate(candidates):
        timeout_sec = 10.0 if idx < len(candidates) - 1 else 20.0
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": _build_gen_config(candidate, response_schema),
        }
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{candidate}:generateContent"
        try:
            async with httpx.AsyncClient(timeout=timeout_sec) as client:
                resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code in (404, 429, 500, 502, 503, 504) and idx < len(candidates) - 1:
                try:
                    resp.raise_for_status()
                except Exception as status_exc:
                    last_exc = status_exc
                continue
            resp.raise_for_status()
            body = resp.json()
            break
        except httpx.HTTPError as exc:
            last_exc = exc
            if idx < len(candidates) - 1:
                continue
            raise

    if body is None:
        if last_exc is not None:
            raise last_exc
        raise RuntimeError("Gemini request returned no response body")

    raw_text = body["candidates"][0]["content"]["parts"][0]["text"]
    parsed = _parse_gemini_json(raw_text)

    transcript = str(parsed.get("transcript") or query or "").strip()
    plan_items: list[ActionPlanItem] = []
    for raw_act in parsed.get("actions", []):
        aid = str(raw_act.get("action_id", "")).strip()
        if aid not in ALLOWLISTED_ACTIONS:
            continue
        params: dict[str, Any] = {}
        if raw_act.get("params_json"):
            try:
                params = json.loads(raw_act["params_json"])
            except Exception:
                params = {}
        safety = str(raw_act.get("safety", "safe")).lower()
        if safety not in ("safe", "elevated", "confirm"):
            safety = "confirm"
        if aid in {"close_app", "defender_full_scan"}:
            safety = "confirm"
        plan_items.append(
            ActionPlanItem(
                action_id=aid,
                label=str(raw_act.get("label", aid)),
                description=str(raw_act.get("description", "")),
                safety=safety,  # type: ignore[arg-type]
                estimated_impact=str(raw_act.get("estimated_impact", "Targeted optimization")),
                params=params,
            )
        )

    _, findings, _ = _diagnose_from_digest(transcript, digest)

    plan = (
        _build_action_plan(
            f"Recommended Actions: {parsed.get('intent', 'System Optimization')}",
            parsed.get("answer", ""),
            plan_items,
            allow_auto=False,
        )
        if plan_items
        else None
    )

    latency = int((time.monotonic() - t0) * 1000)
    return NlpResponse(
        source="gemini",
        transcript=transcript,
        answer=str(parsed.get("answer", "")),
        intent=str(parsed.get("intent", "diagnostic")),
        findings=findings,
        action_plan=plan,
        latency_ms=latency,
    )


async def handle_nlp_query(query: str, history: Optional[list[ChatTurn]] = None) -> NlpResponse:
    fast = _try_fast_path(query)
    if fast is not None:
        log_command("text", query, fast.intent, fast.answer)
        return fast

    digest = _build_compact_digest()
    if get_gemini_api_key():
        try:
            res = await _query_gemini(query=query, audio_bytes=None, mime_type="", digest=digest, history=history)
            log_command("text", query, res.intent, res.answer)
            return res
        except Exception:
            pass

    fallback_ans, findings, recs = _diagnose_from_digest(query, digest)
    plan = _build_action_plan(
        "Recommended Fixes",
        "Based on live read-only diagnostics of your PC.",
        recs,
        allow_auto=False,
    )
    log_command("text", query, "diagnostic_recommendations", fallback_ans)
    return NlpResponse(
        source="fallback",
        transcript=query,
        answer=fallback_ans,
        intent="diagnostic_recommendations",
        findings=findings,
        action_plan=plan,
        latency_ms=18,
    )


async def handle_voice_query(audio_bytes: bytes, mime_type: str, history: Optional[list[ChatTurn]] = None) -> NlpResponse:
    digest = _build_compact_digest()
    if not get_gemini_api_key():
        ans, findings, recs = _diagnose_from_digest("", digest)
        return NlpResponse(
            source="fallback",
            transcript="",
            answer=f"Gemini API key is not configured yet (add it in Settings), so here is a live read-only diagnosis instead: {ans}",
            intent="config_missing",
            findings=findings,
            action_plan=_build_action_plan("Recommended Fixes", "Live PC diagnosis.", recs, allow_auto=False),
            latency_ms=8,
        )
    try:
        res = await _query_gemini(query=None, audio_bytes=audio_bytes, mime_type=mime_type, digest=digest, history=history)
        log_command("voice", res.transcript or "[audio]", res.intent, res.answer)
        return res
    except Exception as exc:
        ans, findings, recs = _diagnose_from_digest("", digest)
        safe_err = _format_voice_error(exc)
        return NlpResponse(
            source="fallback",
            transcript="",
            answer=f"{safe_err}, so here is a live read-only check of your PC: {ans}",
            intent="voice_error",
            findings=findings,
            action_plan=_build_action_plan("Recommended Fixes", "Live PC diagnosis.", recs, allow_auto=False),
            latency_ms=12,
        )
