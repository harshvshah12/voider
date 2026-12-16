from .auditor import scan_windows_event_logs
from .models import PerformanceInsight, PerformanceIntelligenceResponse
from .telemetry import collector


def analyze_performance_intelligence(minutes: int = 15) -> PerformanceIntelligenceResponse:
    """Deterministic time-series pattern analyzer over the Flight Recorder ring buffer + Event Logs.
    Distinguishes real memory pressure from benign Standby cache, CPU vs GPU bounds, and I/O stalls."""
    snap = collector.get_latest()
    ring = collector.get_flight_recorder(minutes=minutes)
    logs = scan_windows_event_logs(hours=24, max_events_per_channel=120)

    n = len(ring)
    avg_cpu = sum(p.cpu_percent for p in ring) / max(1, n)
    avg_ram = sum(p.ram_percent for p in ring) / max(1, n)
    avg_commit = sum(p.commit_percent for p in ring) / max(1, n)
    avg_gpu = sum(p.gpu_percent for p in ring) / max(1, n)
    peak_disk = max((p.disk_io_mbps for p in ring), default=0.0)
    high_ram_samples = sum(1 for p in ring if p.ram_percent >= 78.0)

    insights: list[PerformanceInsight] = []

    # 1. Sustained RAM Pressure vs Standby Cache
    top_ram = snap.top_processes[0] if snap.top_processes else None
    if snap.memory.usage_percent >= 80.0 and snap.memory.commit_percent >= 75.0:
        proc_note = (
            f"{top_ram.name} alone holds {top_ram.ram_mb:.0f} MB across {top_ram.process_count} processes."
            if top_ram
            else ""
        )
        insights.append(
            PerformanceInsight(
                id="ram_pressure",
                category="memory",
                severity="critical" if snap.memory.commit_percent >= 88 else "warning",
                title="Sustained Private Memory & Commit Pressure",
                observation=(
                    f"RAM stayed at {avg_ram:.0f}% avg ({high_ram_samples}/{n} samples ≥78%) with Commit Charge at "
                    f"{snap.memory.commit_percent:.0f}% ({snap.memory.commit_used_gb:.1f}/{snap.memory.commit_limit_gb:.1f} GB)."
                ),
                root_cause=f"This reflects real active commit demand rather than harmless file cache. {proc_note}",
                confidence="high",
                recommended_action_id="trim_working_sets",
                recommended_label="Trim Idle Background Apps",
            )
        )
    elif snap.memory.standby_gb >= 3.5:
        insights.append(
            PerformanceInsight(
                id="standby_cache",
                category="memory",
                severity="ok",
                title="High Standby File Cache (Non-Critical)",
                observation=f"{snap.memory.standby_gb:.1f} GB is held in Windows Standby List while active commit is {snap.memory.commit_percent:.0f}%.",
                root_cause="Windows caches recently closed files in Standby RAM for fast reopen; flush only before large AI/game loads.",
                confidence="high",
                recommended_action_id="flush_standby_list",
                recommended_label="Flush Standby Cache",
            )
        )

    # 2. CPU vs GPU Workload Bound Classification
    if avg_gpu >= 75.0 and avg_cpu < 45.0:
        workload = "GPU-Bound Workload"
        insights.append(
            PerformanceInsight(
                id="gpu_bound",
                category="gpu",
                severity="warning" if snap.gpus and (snap.gpus[0].temperature_c or 0) >= 82 else "ok",
                title="GPU-Bound Compute / Render Load",
                observation=f"GPU utilization averaged {avg_gpu:.0f}% while CPU averaged {avg_cpu:.0f}%.",
                root_cause="Graphics or AI compute is the primary bottleneck; throttling background Electron VRAM consumers helps stability.",
                confidence="high",
                recommended_action_id="activate_profile",
                recommended_label="Activate Max-VRAM / Gaming Mode",
                recommended_params={"profile_id": "max_vram"},
            )
        )
    elif avg_cpu >= 70.0:
        workload = "CPU-Saturated Workload"
        top_cpu = max(snap.top_processes, key=lambda p: p.cpu_percent, default=None)
        insights.append(
            PerformanceInsight(
                id="cpu_saturation",
                category="cpu",
                severity="warning",
                title="Sustained CPU Saturation",
                observation=f"CPU averaged {avg_cpu:.0f}% across the last {minutes}m (current top: {top_cpu.name if top_cpu else 'N/A'}).",
                root_cause="Multi-core scheduling contention can cause UI/audio micro-stutter if background updaters compete for threads.",
                confidence="high",
                recommended_action_id="set_power_plan",
                recommended_label="Switch to High Performance Plan",
                recommended_params={"plan": "high_performance"},
            )
        )
    else:
        workload = "Balanced / Light Load"

    # 3. Disk I/O Burst Analysis
    if peak_disk >= 120.0:
        insights.append(
            PerformanceInsight(
                id="disk_spike",
                category="disk",
                severity="warning",
                title="Heavy Disk I/O Burst Detected",
                observation=f"Disk throughput spiked to {peak_disk:.1f} MB/s during the recent window.",
                root_cause="Large reads/writes or paging spikes can briefly stall interactive UI responsiveness.",
                confidence="medium",
            )
        )

    # 4. Event Log Correlation
    if logs.critical_count > 0 or logs.error_count >= 5:
        top_ev = logs.entries[0] if logs.entries else None
        insights.append(
            PerformanceInsight(
                id="event_corr",
                category="events",
                severity="critical" if logs.critical_count > 0 else "warning",
                title="Correlated Windows Event Log Anomalies",
                observation=f"{logs.critical_count} critical and {logs.error_count} error events in last 24h.",
                root_cause=top_ev.diagnosis if top_ev else "Recurring Windows application or driver faults detected.",
                confidence="high",
            )
        )

    if not insights:
        insights.append(
            PerformanceInsight(
                id="healthy_baseline",
                category="cpu",
                severity="ok",
                title="Healthy Steady-State Telemetry",
                observation=f"Over {n} recent samples: CPU avg {avg_cpu:.0f}%, RAM avg {avg_ram:.0f}%, Commit {avg_commit:.0f}%.",
                root_cause="No sustained resource bottlenecks or event-log crash patterns detected.",
                confidence="high",
            )
        )

    summary = f"{workload} · {len(insights)} diagnostic finding(s) across {n} telemetry samples."
    return PerformanceIntelligenceResponse(
        analyzed_minutes=minutes,
        sample_count=n,
        workload_classification=workload,
        summary=summary,
        insights=insights,
    )
