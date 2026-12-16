from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


class CpuTelemetry(BaseModel):
    name: str
    usage_percent: float
    per_core: list[float]
    cores_physical: int
    cores_logical: int
    freq_current_mhz: float
    freq_max_mhz: float
    context_switches_per_sec: float = 0.0


class MemoryTelemetry(BaseModel):
    total_gb: float
    used_gb: float
    available_gb: float
    usage_percent: float
    active_private_gb: float
    standby_gb: float
    modified_gb: float
    kernel_gb: float
    commit_used_gb: float
    commit_limit_gb: float
    commit_percent: float
    pagefile_used_gb: float
    pagefile_total_gb: float


class GpuProcessVram(BaseModel):
    pid: int
    name: str
    vram_mb: float
    gpu_type: str = "C+G"


class GpuTelemetry(BaseModel):
    index: int = 0
    name: str
    utilization_percent: float
    vram_used_mb: float
    vram_total_mb: float
    vram_percent: float
    temperature_c: Optional[float] = None
    power_draw_w: Optional[float] = None
    fan_percent: Optional[float] = None
    driver_version: Optional[str] = None
    processes: list[GpuProcessVram] = Field(default_factory=list)


class DiskTelemetry(BaseModel):
    device: str
    mountpoint: str
    fstype: str
    total_gb: float
    used_gb: float
    free_gb: float
    used_percent: float


class NetworkTelemetry(BaseModel):
    upload_kbps: float
    download_kbps: float
    total_sent_gb: float
    total_recv_gb: float


class ProcessGroup(BaseModel):
    name: str
    process_count: int
    pids: list[int]
    cpu_percent: float
    ram_mb: float
    private_mb: float
    vram_mb: float = 0.0
    is_protected: bool = False
    is_whitelisted: bool = False
    category: str = "user"
    ppid: Optional[int] = None
    exe_path: str = ""
    is_foreground: bool = False
    disk_read_kbps: float = 0.0
    disk_write_kbps: float = 0.0
    role: Literal["active", "background", "system_critical"] = "background"


class TelemetrySnapshot(BaseModel):
    timestamp: str
    epoch: float
    hostname: str
    os_version: str
    uptime_hours: float
    is_admin: bool
    cpu: CpuTelemetry
    memory: MemoryTelemetry
    gpus: list[GpuTelemetry]
    disks: list[DiskTelemetry]
    disk_read_mbps: float
    disk_write_mbps: float
    network: NetworkTelemetry
    top_processes: list[ProcessGroup]


class FlightRecorderPoint(BaseModel):
    timestamp: str
    epoch: float
    cpu_percent: float
    ram_percent: float
    commit_percent: float
    gpu_percent: float
    vram_percent: float
    disk_io_mbps: float
    net_kbps: float
    top_cpu_process: str
    top_cpu_value: float
    top_ram_process: str
    top_ram_mb: float


class EventLogEntry(BaseModel):
    id: str
    channel: str
    event_id: int
    level: str
    source: str
    last_seen: str
    count: int
    plain_title: str
    diagnosis: str
    raw_excerpt: str
    fix_hint: str
    action_id: Optional[str] = None


class LogsAuditResponse(BaseModel):
    scanned_hours: int
    critical_count: int
    error_count: int
    warning_count: int
    minidump_count: int
    entries: list[EventLogEntry]


class SettingAuditItem(BaseModel):
    id: str
    category: str
    title: str
    current_value: str
    recommended_value: str
    status: Literal["optimal", "suboptimal", "info"]
    impact: Literal["high", "medium", "low"]
    explanation: str
    can_auto_fix: bool = False
    action_id: Optional[str] = None
    action_params: dict[str, Any] = Field(default_factory=dict)


class StartupItem(BaseModel):
    name: str
    command: str
    location: str
    enabled: bool
    impact_estimate: Literal["high", "medium", "low"]
    boot_delay_ms_est: int = 250
    can_toggle: bool = True
    requires_admin: bool = False


class SettingsAuditResponse(BaseModel):
    power_plan: str
    power_plan_guid: str
    settings: list[SettingAuditItem]
    startup_items: list[StartupItem]


class ReportPillar(BaseModel):
    key: str
    label: str
    score: int
    status: Literal["healthy", "attention", "critical"]
    detail: str


class ReportRecommendation(BaseModel):
    id: str
    title: str
    impact: Literal["high", "medium", "low"]
    safety: Literal["zero_risk", "rebuildable", "confirm_required"]
    estimated_gain: str
    reason: str
    action_id: str
    params: dict[str, Any] = Field(default_factory=dict)


class SystemReport(BaseModel):
    id: str
    created_at: str
    vitality_score: int
    grade: str
    headline: str
    pillars: list[ReportPillar]
    top_bottlenecks: list[str]
    recommendations: list[ReportRecommendation]
    markdown: str


class CacheTarget(BaseModel):
    id: str
    tier: Literal[1, 2, 3]
    tier_label: str
    name: str
    path: str
    size_mb: float
    file_count: int
    safe_auto_clean: bool
    description: str


class CacheScanResponse(BaseModel):
    scanned_at: str
    total_reclaimable_mb: float
    tier1_mb: float
    tier2_mb: float
    tier3_mb: float
    targets: list[CacheTarget]


class ActionPlanItem(BaseModel):
    action_id: str
    label: str
    description: str
    safety: Literal["safe", "elevated", "confirm"]
    estimated_impact: str
    params: dict[str, Any] = Field(default_factory=dict)
    scope: str = ""
    reversible: bool = True
    reversibility: Literal["reversible", "rebuildable", "irreversible", "read_only"] = "reversible"
    requires_restart: bool = False
    requires_signout: bool = False
    risk_level: Literal["read_only", "low", "medium", "high"] = "low"


class ActionPlan(BaseModel):
    plan_id: str
    title: str
    summary: str
    requires_confirmation: bool = True
    requires_elevation: bool = False
    auto_execute: bool = False
    items: list[ActionPlanItem]


class VisibleDiffItem(BaseModel):
    metric: str
    before: str
    after: str
    delta: str
    improved: bool = True
    navigate_to: Optional[str] = None


class PlanExecutionResponse(BaseModel):
    results: list["ExecutionResult"]
    diffs: list[VisibleDiffItem] = Field(default_factory=list)
    summary: str = ""


class DefenderStatusResponse(BaseModel):
    available: bool
    realtime_protection: bool
    antivirus_enabled: bool
    signature_version: str = ""
    last_quick_scan_age_days: Optional[int] = None
    active_scan_running: bool = False
    active_scan_type: Optional[str] = None
    last_scan_result: Optional[str] = None


class ExecuteActionRequest(BaseModel):
    action_id: str
    params: dict[str, Any] = Field(default_factory=dict)
    confirmed: bool = False


class ExecutePlanRequest(BaseModel):
    items: list[ActionPlanItem]
    confirmed: bool = False


class ExecutionResult(BaseModel):
    ok: bool
    action_id: str
    message: str
    status: Literal["applied", "partial", "failed"] = "applied"
    reclaimed_ram_mb: float = 0.0
    reclaimed_disk_mb: float = 0.0
    requires_elevation: bool = False
    rollback_id: Optional[int] = None
    details: dict[str, Any] = Field(default_factory=dict)


class RollbackEntry(BaseModel):
    id: int
    created_at: str
    action_type: str
    target: str
    summary: str
    undone: bool
    can_undo: bool


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    text: str


class NlpQueryRequest(BaseModel):
    query: str
    history: list[ChatTurn] = Field(default_factory=list)


class DiagnosisFinding(BaseModel):
    label: str
    value: str
    severity: Literal["ok", "warning", "critical"] = "ok"


class NlpResponse(BaseModel):
    source: Literal["fast_path", "gemini", "fallback"]
    transcript: str
    answer: str
    intent: str
    findings: list[DiagnosisFinding] = Field(default_factory=list)
    action_plan: Optional[ActionPlan] = None
    immediate_data: Optional[dict[str, Any]] = None
    latency_ms: int


# --- MangoDisk-inspired Storage, Privacy, Optimization & History Models ---


class DiskTreeNode(BaseModel):
    name: str
    path: str
    size_bytes: int
    size_gb: float
    percent: float
    file_count: int
    is_dir: bool = True
    children: list["DiskTreeNode"] = Field(default_factory=list)


class DiskScanStatus(BaseModel):
    scan_id: str
    drive: str
    status: Literal["idle", "scanning", "completed", "cancelled", "error"]
    current_item: str = ""
    files_checked: int = 0
    bytes_scanned: int = 0
    gb_scanned: float = 0.0
    elapsed_sec: float = 0.0
    error: Optional[str] = None
    root: Optional[DiskTreeNode] = None


class LargeFileItem(BaseModel):
    path: str
    name: str
    directory: str
    size_mb: float
    extension: str
    modified_at: str
    category: str


class LargeFilesResponse(BaseModel):
    drive: str
    min_size_mb: float
    scanned_files: int
    total_mb: float
    total_matching_count: int = 0
    total_matching_mb: float = 0.0
    items: list[LargeFileItem]


class DuplicateFileItem(BaseModel):
    path: str
    name: str
    directory: str
    modified_at: str
    suggested_keep: bool = False


class DuplicateGroup(BaseModel):
    hash_id: str
    size_mb: float
    wasted_mb: float
    count: int
    files: list[DuplicateFileItem]


class DuplicatesResponse(BaseModel):
    root_path: str
    scanned_files: int
    total_wasted_mb: float
    groups: list[DuplicateGroup]


class DeleteFilesRequest(BaseModel):
    paths: list[str]
    use_recycle_bin: bool = True
    confirmed: bool = False


class PrivacyTarget(BaseModel):
    id: str
    category: str
    name: str
    description: str
    paths: list[str]
    size_mb: float
    item_count: int
    safe_note: str
    requires_app_close: Optional[str] = None


class PrivacyScanResponse(BaseModel):
    scanned_at: str
    total_mb: float
    targets: list[PrivacyTarget]


class OptimizationToggle(BaseModel):
    id: str
    category: Literal["performance", "productivity", "privacy", "storage", "gaming", "appearance"]
    title: str
    description: str
    impact_note: str
    current_enabled: bool
    recommended_enabled: bool
    requires_admin: bool = False
    requires_restart: bool = False
    requires_signout: bool = False
    affects_all_users: bool = False
    reversible: bool = True
    risk_level: Literal["low", "medium"] = "low"


class ApplyOptimizationsRequest(BaseModel):
    changes: dict[str, bool]
    confirmed: bool = False


class StartupToggleRequest(BaseModel):
    name: str
    location: str
    enable: bool
    confirmed: bool = False


class InstalledAppItem(BaseModel):
    id: str
    name: str
    publisher: str
    version: str
    size_mb: float
    install_date: str
    uninstall_string: str
    quiet_uninstall_string: str = ""


class UninstallAppRequest(BaseModel):
    app_id: str
    confirmed: bool = False


class OperationHistoryItem(BaseModel):
    id: str
    created_at: str
    source: Literal["action", "command"]
    action_type: str
    target: str
    summary: str
    can_undo: bool = False
    undone: bool = False
    rollback_id: Optional[int] = None


# --- Hardware Health, Performance Intelligence, Benchmarks & Developer Storage ---


class ThermalSensorReading(BaseModel):
    label: str
    value_c: Optional[float] = None
    source: Literal["sensor", "unavailable"] = "unavailable"
    note: str = ""


class BatteryHealth(BaseModel):
    present: bool = False
    charge_percent: Optional[int] = None
    plugged_in: Optional[bool] = None
    status: str = "Desktop / Not detected"
    wear_percent: Optional[float] = None
    design_capacity_mwh: Optional[int] = None
    full_charge_capacity_mwh: Optional[int] = None


class StorageHealthItem(BaseModel):
    friendly_name: str
    media_type: str
    health_status: str
    temperature_c: Optional[float] = None
    wear_percent: Optional[float] = None
    read_errors_uncorrected: Optional[int] = None


class HardwareHealthSnapshot(BaseModel):
    collected_at: str
    cpu_thermal: ThermalSensorReading
    battery: BatteryHealth
    storage_drives: list[StorageHealthItem] = Field(default_factory=list)
    gpu_vendor_summary: str = ""
    notes: list[str] = Field(default_factory=list)


class PerformanceInsight(BaseModel):
    id: str
    category: Literal["memory", "cpu", "disk", "gpu", "thermals", "events"]
    severity: Literal["ok", "warning", "critical"]
    title: str
    observation: str
    root_cause: str
    confidence: Literal["high", "medium", "low"]
    recommended_action_id: Optional[str] = None
    recommended_label: Optional[str] = None
    recommended_params: dict[str, Any] = Field(default_factory=dict)


class PerformanceIntelligenceResponse(BaseModel):
    analyzed_minutes: int
    sample_count: int
    workload_classification: str
    summary: str
    insights: list[PerformanceInsight] = Field(default_factory=list)


class BenchmarkRun(BaseModel):
    id: str
    created_at: str
    label: str
    power_plan: str
    cpu_ops_per_sec: float
    memory_bandwidth_mbps: float
    memory_latency_ns: float
    disk_write_mbps: float
    disk_read_mbps: float
    ui_responsiveness_ms: float
    composite_score: int
    conditions: dict[str, Any] = Field(default_factory=dict)


class BenchmarkRequest(BaseModel):
    label: str = "Snapshot"
    confirmed: bool = True


class DevStorageItem(BaseModel):
    id: str
    kind: str
    name: str
    path: str
    size_mb: float
    age_days: int
    safe_to_clean: bool
    note: str


class DevStorageResponse(BaseModel):
    scanned_roots: list[str]
    total_mb: float
    items: list[DevStorageItem]


class ApiKeyRequest(BaseModel):
    api_key: str
    confirmed: bool = True
