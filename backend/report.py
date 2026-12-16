from datetime import datetime, timezone
import uuid

from .auditor import audit_pc_settings, scan_windows_event_logs
from .db import save_report
from .models import ReportPillar, ReportRecommendation, SystemReport
from .optimizer import scan_cleanable_caches
from .telemetry import collector


def _status_from_score(score: int) -> str:
    if score >= 80:
        return "healthy"
    if score >= 55:
        return "attention"
    return "critical"


def _grade_from_score(score: int) -> str:
    if score >= 90:
        return "A"
    if score >= 80:
        return "B+"
    if score >= 70:
        return "B"
    if score >= 55:
        return "C"
    return "D"


def generate_system_report() -> SystemReport:
    snap = collector.get_latest()
    logs = scan_windows_event_logs(hours=48)
    settings_audit = audit_pc_settings()
    caches = scan_cleanable_caches()

    # 1. Compute pillar
    cpu_pct = snap.cpu.usage_percent
    compute_score = int(max(20, min(100, 100 - max(0.0, cpu_pct - 25.0) * 1.1)))
    compute_detail = f"{snap.cpu.usage_percent}% CPU across {snap.cpu.cores_logical} threads at {snap.cpu.freq_current_mhz:.0f} MHz."

    # 2. Memory & Commit pillar
    ram_pct = snap.memory.usage_percent
    commit_pct = snap.memory.commit_percent
    mem_penalty = max(0.0, ram_pct - 55.0) * 1.15 + max(0.0, commit_pct - 65.0) * 0.9
    mem_score = int(max(15, min(100, 100 - mem_penalty)))
    mem_detail = (
        f"{snap.memory.used_gb:.1f}/{snap.memory.total_gb:.1f} GB RAM used ({ram_pct}%), "
        f"Standby {snap.memory.standby_gb:.1f} GB, Commit {commit_pct}%."
    )

    # 3. GPU & VRAM pillar
    if snap.gpus:
        g = snap.gpus[0]
        vram_penalty = max(0.0, g.vram_percent - 65.0) * 1.1
        temp_penalty = max(0.0, (g.temperature_c or 50.0) - 75.0) * 1.6
        gpu_score = int(max(25, min(100, 100 - vram_penalty - temp_penalty)))
        temp_txt = f"{g.temperature_c:.0f}C" if g.temperature_c is not None else "N/A"
        gpu_detail = f"{g.name}: {g.utilization_percent}% load, {g.vram_used_mb:.0f}/{g.vram_total_mb:.0f} MB VRAM, {temp_txt}."
    else:
        gpu_score = 85
        gpu_detail = "No dedicated NVIDIA GPU telemetry reported."

    # 4. Storage Hygiene pillar (only penalize disposable Tier 1+2 caches, not Tier 3 Downloads installers)
    max_disk_pct = max((d.used_percent for d in snap.disks), default=50.0)
    safe_cache_mb = caches.tier1_mb + caches.tier2_mb
    bloat_penalty = min(25.0, safe_cache_mb / 500.0)
    space_penalty = max(0.0, max_disk_pct - 75.0) * 1.8
    storage_score = int(max(20, min(100, 100 - bloat_penalty - space_penalty)))
    storage_detail = f"{safe_cache_mb:.0f} MB safe cleanable caches detected; peak volume {max_disk_pct:.0f}% full."

    # 5. OS Settings & Startup pillar
    subopt = sum(1 for s in settings_audit.settings if s.status == "suboptimal")
    heavy_startup = sum(1 for st in settings_audit.startup_items if st.enabled and st.impact_estimate == "high")
    settings_score = int(max(30, min(100, 100 - subopt * 14 - heavy_startup * 7)))
    settings_detail = f"Power plan: {settings_audit.power_plan}. {len([s for s in settings_audit.startup_items if s.enabled])} enabled startup entries."

    # 6. Log Stability pillar
    log_penalty = logs.critical_count * 18 + min(30, logs.error_count * 2.5) + logs.minidump_count * 12
    log_score = int(max(20, min(100, 100 - log_penalty)))
    log_detail = f"Last {logs.scanned_hours}h: {logs.critical_count} critical, {logs.error_count} errors, {logs.minidump_count} minidumps."

    pillars = [
        ReportPillar(key="compute", label="Compute & Thermals", score=compute_score, status=_status_from_score(compute_score), detail=compute_detail),  # type: ignore[arg-type]
        ReportPillar(key="memory", label="Memory & Commit", score=mem_score, status=_status_from_score(mem_score), detail=mem_detail),  # type: ignore[arg-type]
        ReportPillar(key="gpu", label="GPU & VRAM", score=gpu_score, status=_status_from_score(gpu_score), detail=gpu_detail),  # type: ignore[arg-type]
        ReportPillar(key="storage", label="Storage Hygiene", score=storage_score, status=_status_from_score(storage_score), detail=storage_detail),  # type: ignore[arg-type]
        ReportPillar(key="settings", label="Settings & Startup", score=settings_score, status=_status_from_score(settings_score), detail=settings_detail),  # type: ignore[arg-type]
        ReportPillar(key="logs", label="Log Stability", score=log_score, status=_status_from_score(log_score), detail=log_detail),  # type: ignore[arg-type]
    ]

    vitality = int(
        round(
            compute_score * 0.18
            + mem_score * 0.25
            + gpu_score * 0.15
            + storage_score * 0.14
            + settings_score * 0.12
            + log_score * 0.16
        )
    )

    bottlenecks: list[str] = []
    if ram_pct > 75 or commit_pct > 80:
        top_ram = snap.top_processes[0] if snap.top_processes else None
        top_txt = f" Top consumer: {top_ram.name} ({top_ram.ram_mb:.0f} MB)." if top_ram else ""
        bottlenecks.append(f"Memory pressure is elevated at {ram_pct}% physical / {commit_pct}% commit.{top_txt}")
    if snap.memory.standby_gb >= 2.0:
        bottlenecks.append(f"{snap.memory.standby_gb:.1f} GB held in Windows Standby List (reclaimable before heavy workloads).")
    if caches.tier1_mb + caches.tier2_mb >= 300:
        bottlenecks.append(f"{caches.tier1_mb + caches.tier2_mb:.0f} MB accumulated across Temp, Shader, and package caches.")
    if logs.critical_count > 0 or logs.error_count > 10:
        top_ev = logs.entries[0].plain_title if logs.entries else "System errors"
        bottlenecks.append(f"Windows Event Logs recorded {logs.critical_count} critical and {logs.error_count} error events ({top_ev}).")
    if snap.gpus and snap.gpus[0].vram_percent > 75:
        g = snap.gpus[0]
        bottlenecks.append(f"GPU VRAM is {g.vram_percent:.0f}% full ({g.vram_used_mb:.0f} / {g.vram_total_mb:.0f} MB).")
    if not bottlenecks:
        bottlenecks.append("No acute hardware bottlenecks detected right now; system headroom looks balanced.")

    recs: list[ReportRecommendation] = []
    if snap.memory.usage_percent > 55 or snap.memory.standby_gb > 1.0:
        recs.append(
            ReportRecommendation(
                id="rec_trim_ram",
                title="Trim Background App Working Sets",
                impact="high" if snap.memory.usage_percent > 72 else "medium",
                safety="zero_risk",
                estimated_gain=f"~{max(200, int(snap.memory.standby_gb * 350))} MB physical RAM",
                reason="Pages out idle background applications while keeping your IDE, terminals, and OS protected.",
                action_id="trim_working_sets",
            )
        )
    if snap.memory.standby_gb >= 1.5:
        recs.append(
            ReportRecommendation(
                id="rec_standby_flush",
                title="Purge Standby & Modified Page Lists",
                impact="medium",
                safety="confirm_required",
                estimated_gain=f"Up to {snap.memory.standby_gb:.1f} GB Standby RAM",
                reason="Clears stale cached pages before starting heavy local AI models or games (requires UAC elevation).",
                action_id="flush_standby_list",
            )
        )
    if caches.tier1_mb + caches.tier2_mb >= 50:
        recs.append(
            ReportRecommendation(
                id="rec_clean_caches",
                title="Purge Safe OS, Shader & Dev Caches",
                impact="high" if (caches.tier1_mb + caches.tier2_mb) > 1000 else "medium",
                safety="rebuildable",
                estimated_gain=f"{caches.tier1_mb + caches.tier2_mb:.0f} MB disk space",
                reason="Clears Windows Temp, browser media caches (keeping logins), and rebuildable Shader/pip/npm caches.",
                action_id="clean_caches",
                params={"max_tier": 2},
            )
        )
    for st in settings_audit.settings:
        if st.status == "suboptimal" and st.can_auto_fix and st.action_id:
            recs.append(
                ReportRecommendation(
                    id=f"rec_{st.id}",
                    title=f"Optimize {st.title}",
                    impact=st.impact,
                    safety="zero_risk",
                    estimated_gain=f"{st.current_value} -> {st.recommended_value}",
                    reason=st.explanation,
                    action_id=st.action_id,
                    params=st.action_params,
                )
            )

    created_at = datetime.now(timezone.utc).isoformat()
    report_id = f"rpt_{uuid.uuid4().hex[:8]}"
    headline = f"System Vitality {vitality}/100 ({_grade_from_score(vitality)}) — {bottlenecks[0]}"

    md_lines = [
        f"# Voider System Vitality Report ({report_id})",
        f"- **Generated:** {created_at}",
        f"- **Host:** {snap.hostname} ({snap.os_version})",
        f"- **Vitality Score:** {vitality}/100 (Grade {_grade_from_score(vitality)})",
        "",
        "## Pillar Breakdown",
        *[f"- **{p.label}:** {p.score}/100 ({p.status}) — {p.detail}" for p in pillars],
        "",
        "## Detected Bottlenecks",
        *[f"- {b}" for b in bottlenecks],
        "",
        "## Recommended Actions",
        *[f"- **{r.title}** ({r.estimated_gain}, {r.safety}): {r.reason}" for r in recs],
    ]
    markdown = "\n".join(md_lines)

    report = SystemReport(
        id=report_id,
        created_at=created_at,
        vitality_score=vitality,
        grade=_grade_from_score(vitality),
        headline=headline,
        pillars=pillars,
        top_bottlenecks=bottlenecks,
        recommendations=recs,
        markdown=markdown,
    )
    save_report(report_id, created_at, vitality, report.model_dump_json(), markdown)
    return report
