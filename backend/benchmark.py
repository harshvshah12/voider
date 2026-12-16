from datetime import datetime, timezone
import os
from pathlib import Path
import time
import uuid

from .auditor import _get_active_power_plan
from .db import list_benchmarks, save_benchmark_run
from .models import BenchmarkRun
from .telemetry import collector


def run_micro_benchmark(label: str = "Snapshot") -> BenchmarkRun:
    """Runs repeatable, deterministic CPU, Memory, Disk, and Loop Responsiveness micro-benchmarks
    so Before vs After optimizations can be verified with real measured numbers."""
    snap = collector.get_latest()
    _, plan_name = _get_active_power_plan()

    # 1. CPU Integer/Float Compute Throughput (~0.25s deterministic workload)
    t0 = time.perf_counter()
    acc = 0
    iterations = 1_200_000
    for i in range(1, iterations):
        acc += (i * 31) ^ (i >> 3)
    cpu_dt = max(0.001, time.perf_counter() - t0)
    cpu_ops_per_sec = round((iterations / cpu_dt) / 1000.0, 1)  # k-ops/sec

    # 2. Memory Sequential Bandwidth & Allocation Latency (~32 MB bytearray copy)
    buf_size = 32 * 1024 * 1024
    src = bytearray(b"\x5a" * buf_size)
    t_mem0 = time.perf_counter()
    dst = bytearray(src)
    mem_dt = max(0.0005, time.perf_counter() - t_mem0)
    del src, dst
    memory_bandwidth_mbps = round((buf_size / (1024 ** 2)) / mem_dt, 1)

    # Pointer-step / dict lookup micro-latency (ns per op)
    t_lat0 = time.perf_counter()
    table = {i: i + 1 for i in range(4096)}
    idx = 0
    for _ in range(100_000):
        idx = table.get(idx & 4095, 0)
    lat_dt = max(0.0001, time.perf_counter() - t_lat0)
    memory_latency_ns = round((lat_dt / 100_000) * 1e9, 1)

    # 3. Temp-Directory Sequential Disk Write & Read (16 MB scratch file, immediately deleted)
    temp_dir = Path(os.environ.get("TEMP", str(Path.home())))
    test_file = temp_dir / f"voider_bench_{uuid.uuid4().hex[:8]}.tmp"
    payload = os.urandom(1024 * 1024)  # 1 MB block
    blocks = 16
    disk_write_mbps = 0.0
    disk_read_mbps = 0.0
    try:
        t_w0 = time.perf_counter()
        with open(test_file, "wb") as f:
            for _ in range(blocks):
                f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        w_dt = max(0.001, time.perf_counter() - t_w0)
        disk_write_mbps = round(blocks / w_dt, 1)

        t_r0 = time.perf_counter()
        with open(test_file, "rb") as f:
            while f.read(1024 * 1024):
                pass
        r_dt = max(0.001, time.perf_counter() - t_r0)
        disk_read_mbps = round(blocks / r_dt, 1)
    finally:
        test_file.unlink(missing_ok=True)

    # 4. Scheduling / Responsiveness Jitter Check (10x 2ms sleep drift in ms)
    drifts: list[float] = []
    for _ in range(10):
        ts = time.perf_counter()
        time.sleep(0.002)
        drifts.append(max(0.0, (time.perf_counter() - ts - 0.002) * 1000.0))
    ui_resp_ms = round(sum(drifts) / len(drifts), 2)

    # Composite 0-100 score normalized cleanly
    cpu_norm = min(100.0, (cpu_ops_per_sec / 6500.0) * 100.0)
    mem_norm = min(100.0, (memory_bandwidth_mbps / 6000.0) * 100.0)
    disk_norm = min(100.0, ((disk_write_mbps + disk_read_mbps) / 1400.0) * 100.0)
    resp_norm = max(10.0, min(100.0, 100.0 - ui_resp_ms * 4.0))
    composite = int(round(cpu_norm * 0.35 + mem_norm * 0.25 + disk_norm * 0.25 + resp_norm * 0.15))

    run = BenchmarkRun(
        id=f"bench_{uuid.uuid4().hex[:8]}",
        created_at=datetime.now(timezone.utc).isoformat(),
        label=label.strip() or "Snapshot",
        power_plan=plan_name,
        cpu_ops_per_sec=cpu_ops_per_sec,
        memory_bandwidth_mbps=memory_bandwidth_mbps,
        memory_latency_ns=memory_latency_ns,
        disk_write_mbps=disk_write_mbps,
        disk_read_mbps=disk_read_mbps,
        ui_responsiveness_ms=ui_resp_ms,
        composite_score=composite,
        conditions={
            "cpu_load_pct": snap.cpu.usage_percent,
            "ram_used_pct": snap.memory.usage_percent,
            "standby_gb": snap.memory.standby_gb,
            "checksum": acc & 0xFFFF,
        },
    )
    save_benchmark_run(run.model_dump())
    return run


def get_benchmark_history(limit: int = 20) -> list[BenchmarkRun]:
    import json

    rows = list_benchmarks(limit=limit)
    out: list[BenchmarkRun] = []
    for r in rows:
        out.append(
            BenchmarkRun(
                id=r["id"],
                created_at=r["created_at"],
                label=r["label"],
                power_plan=r["power_plan"],
                cpu_ops_per_sec=r["cpu_ops_per_sec"],
                memory_bandwidth_mbps=r["memory_bandwidth_mbps"],
                memory_latency_ns=r["memory_latency_ns"],
                disk_write_mbps=r["disk_write_mbps"],
                disk_read_mbps=r["disk_read_mbps"],
                ui_responsiveness_ms=r["ui_responsiveness_ms"],
                composite_score=r["composite_score"],
                conditions=json.loads(r["conditions_json"]),
            )
        )
    return out
