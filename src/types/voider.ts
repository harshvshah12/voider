export interface CpuTelemetry {
  name: string;
  usage_percent: number;
  per_core: number[];
  cores_physical: number;
  cores_logical: number;
  freq_current_mhz: number;
  freq_max_mhz: number;
  context_switches_per_sec: number;
}

export interface MemoryTelemetry {
  total_gb: number;
  used_gb: number;
  available_gb: number;
  usage_percent: number;
  active_private_gb: number;
  standby_gb: number;
  modified_gb: number;
  kernel_gb: number;
  commit_used_gb: number;
  commit_limit_gb: number;
  commit_percent: number;
  pagefile_used_gb: number;
  pagefile_total_gb: number;
}

export interface GpuProcessVram {
  pid: number;
  name: string;
  vram_mb: number;
  gpu_type: string;
}

export interface GpuTelemetry {
  index: number;
  name: string;
  utilization_percent: number;
  vram_used_mb: number;
  vram_total_mb: number;
  vram_percent: number;
  temperature_c: number | null;
  power_draw_w: number | null;
  fan_percent: number | null;
  driver_version: string | null;
  processes: GpuProcessVram[];
}

export interface DiskTelemetry {
  device: string;
  mountpoint: string;
  fstype: string;
  total_gb: number;
  used_gb: number;
  free_gb: number;
  used_percent: number;
}

export interface NetworkTelemetry {
  upload_kbps: number;
  download_kbps: number;
  total_sent_gb: number;
  total_recv_gb: number;
}

export interface ProcessGroup {
  name: string;
  process_count: number;
  pids: number[];
  cpu_percent: number;
  ram_mb: number;
  private_mb: number;
  vram_mb: number;
  is_protected: boolean;
  is_whitelisted: boolean;
  category: string;
  ppid?: number | null;
  exe_path?: string;
  is_foreground?: boolean;
  disk_read_kbps?: number;
  disk_write_kbps?: number;
  role?: "active" | "background" | "system_critical";
}

export interface TelemetrySnapshot {
  timestamp: string;
  epoch: number;
  hostname: string;
  os_version: string;
  uptime_hours: number;
  is_admin: boolean;
  cpu: CpuTelemetry;
  memory: MemoryTelemetry;
  gpus: GpuTelemetry[];
  disks: DiskTelemetry[];
  disk_read_mbps: number;
  disk_write_mbps: number;
  network: NetworkTelemetry;
  top_processes: ProcessGroup[];
}

export interface FlightRecorderPoint {
  timestamp: string;
  epoch: number;
  cpu_percent: number;
  ram_percent: number;
  commit_percent: number;
  gpu_percent: number;
  vram_percent: number;
  disk_io_mbps: number;
  net_kbps: number;
  top_cpu_process: string;
  top_cpu_value: number;
  top_ram_process: string;
  top_ram_mb: number;
}

export interface EventLogEntry {
  id: string;
  channel: string;
  event_id: number;
  level: string;
  source: string;
  last_seen: string;
  count: number;
  plain_title: string;
  diagnosis: string;
  raw_excerpt: string;
  fix_hint: string;
  action_id: string | null;
}

export interface LogsAuditResponse {
  scanned_hours: number;
  critical_count: number;
  error_count: number;
  warning_count: number;
  minidump_count: number;
  entries: EventLogEntry[];
}

export interface SettingAuditItem {
  id: string;
  category: string;
  title: string;
  current_value: string;
  recommended_value: string;
  status: "optimal" | "suboptimal" | "info";
  impact: "high" | "medium" | "low";
  explanation: string;
  can_auto_fix: boolean;
  action_id: string | null;
  action_params: Record<string, unknown>;
}

export interface StartupItem {
  name: string;
  command: string;
  location: string;
  enabled: boolean;
  impact_estimate: "high" | "medium" | "low";
  boot_delay_ms_est?: number;
  can_toggle?: boolean;
  requires_admin?: boolean;
}

export interface SettingsAuditResponse {
  power_plan: string;
  power_plan_guid: string;
  settings: SettingAuditItem[];
  startup_items: StartupItem[];
}

export interface ReportPillar {
  key: string;
  label: string;
  score: number;
  status: "healthy" | "attention" | "critical";
  detail: string;
}

export interface ReportRecommendation {
  id: string;
  title: string;
  impact: "high" | "medium" | "low";
  safety: "zero_risk" | "rebuildable" | "confirm_required";
  estimated_gain: string;
  reason: string;
  action_id: string;
  params: Record<string, unknown>;
}

export interface SystemReport {
  id: string;
  created_at: string;
  vitality_score: number;
  grade: string;
  headline: string;
  pillars: ReportPillar[];
  top_bottlenecks: string[];
  recommendations: ReportRecommendation[];
  markdown: string;
}

export interface CacheTarget {
  id: string;
  tier: 1 | 2 | 3;
  tier_label: string;
  name: string;
  path: string;
  size_mb: number;
  file_count: number;
  safe_auto_clean: boolean;
  description: string;
}

export interface CacheScanResponse {
  scanned_at: string;
  total_reclaimable_mb: number;
  tier1_mb: number;
  tier2_mb: number;
  tier3_mb: number;
  targets: CacheTarget[];
}

export interface ActionPlanItem {
  action_id: string;
  label: string;
  description: string;
  safety: "safe" | "elevated" | "confirm";
  estimated_impact: string;
  params: Record<string, unknown>;
  scope?: string;
  reversible?: boolean;
  reversibility?: "reversible" | "rebuildable" | "irreversible" | "read_only";
  requires_restart?: boolean;
  requires_signout?: boolean;
  risk_level?: "read_only" | "low" | "medium" | "high";
}

export interface ActionPlan {
  plan_id: string;
  title: string;
  summary: string;
  requires_confirmation: boolean;
  requires_elevation: boolean;
  auto_execute: boolean;
  items: ActionPlanItem[];
}

export interface VisibleDiffItem {
  metric: string;
  before: string;
  after: string;
  delta: string;
  improved: boolean;
  navigate_to?: string | null;
}

export interface PlanExecutionResponse {
  results: ExecutionResult[];
  diffs: VisibleDiffItem[];
  summary: string;
}

export interface DefenderStatusResponse {
  available: boolean;
  realtime_protection: boolean;
  antivirus_enabled: boolean;
  signature_version: string;
  last_quick_scan_age_days: number | null;
  active_scan_running: boolean;
  active_scan_type: string | null;
  last_scan_result: string | null;
}

export interface ExecutionResult {
  ok: boolean;
  action_id: string;
  message: string;
  status?: "applied" | "partial" | "failed";
  reclaimed_ram_mb: number;
  reclaimed_disk_mb: number;
  requires_elevation: boolean;
  rollback_id: number | null;
  details: Record<string, unknown>;
}

export interface RollbackEntry {
  id: number;
  created_at: string;
  action_type: string;
  target: string;
  summary: string;
  undone: boolean;
  can_undo: boolean;
}

export interface ChatTurn {
  role: "user" | "assistant";
  text: string;
}

export interface DiagnosisFinding {
  label: string;
  value: string;
  severity: "ok" | "warning" | "critical";
}

export interface NlpResponse {
  source: "fast_path" | "gemini" | "fallback";
  transcript: string;
  answer: string;
  intent: string;
  findings?: DiagnosisFinding[];
  action_plan: ActionPlan | null;
  immediate_data: Record<string, unknown> | null;
  latency_ms: number;
}

export interface DiskTreeNode {
  name: string;
  path: string;
  size_bytes: number;
  size_gb: number;
  percent: number;
  file_count: number;
  is_dir: boolean;
  children: DiskTreeNode[];
}

export interface DiskScanStatus {
  scan_id: string;
  drive: string;
  status: "idle" | "scanning" | "completed" | "cancelled" | "error";
  current_item: string;
  files_checked: number;
  bytes_scanned: number;
  gb_scanned: number;
  elapsed_sec: number;
  error?: string | null;
  root?: DiskTreeNode | null;
}

export interface LargeFileItem {
  path: string;
  name: string;
  directory: string;
  size_mb: number;
  extension: string;
  modified_at: string;
  category: string;
}

export interface LargeFilesResponse {
  drive: string;
  min_size_mb: number;
  scanned_files: number;
  total_mb: number;
  total_matching_count?: number;
  total_matching_mb?: number;
  items: LargeFileItem[];
}

export interface DuplicateFileItem {
  path: string;
  name: string;
  directory: string;
  modified_at: string;
  suggested_keep?: boolean;
}

export interface DuplicateGroup {
  hash_id: string;
  size_mb: number;
  wasted_mb: number;
  count: number;
  files: DuplicateFileItem[];
}

export interface DuplicatesResponse {
  root_path: string;
  scanned_files: number;
  total_wasted_mb: number;
  groups: DuplicateGroup[];
}

export interface PrivacyTarget {
  id: string;
  category: string;
  name: string;
  description: string;
  paths: string[];
  size_mb: number;
  item_count: number;
  safe_note: string;
  requires_app_close?: string | null;
}

export interface PrivacyScanResponse {
  scanned_at: string;
  total_mb: number;
  targets: PrivacyTarget[];
}

export interface OptimizationToggle {
  id: string;
  category: "performance" | "productivity" | "privacy" | "storage" | "gaming" | "appearance";
  title: string;
  description: string;
  impact_note: string;
  current_enabled: boolean;
  recommended_enabled: boolean;
  requires_admin: boolean;
  requires_restart: boolean;
  requires_signout?: boolean;
  affects_all_users: boolean;
  reversible: boolean;
  risk_level: "low" | "medium";
}

export interface InstalledAppItem {
  id: string;
  name: string;
  publisher: string;
  version: string;
  size_mb: number;
  install_date: string;
  uninstall_string: string;
  quiet_uninstall_string: string;
}

export interface OperationHistoryItem {
  id: string;
  created_at: string;
  source: "action" | "command";
  action_type: string;
  target: string;
  summary: string;
  can_undo: boolean;
  undone: boolean;
  rollback_id?: number | null;
}

export interface ModeProfile {
  id: string;
  name: string;
  description: string;
  power_plan: string;
}

export interface ThermalSensorReading {
  label: string;
  value_c: number | null;
  source: "sensor" | "unavailable";
  note: string;
}

export interface BatteryHealth {
  present: boolean;
  charge_percent?: number | null;
  plugged_in?: boolean | null;
  status: string;
  wear_percent?: number | null;
  design_capacity_mwh?: number | null;
  full_charge_capacity_mwh?: number | null;
}

export interface StorageHealthItem {
  friendly_name: string;
  media_type: string;
  health_status: string;
  temperature_c?: number | null;
  wear_percent?: number | null;
  read_errors_uncorrected?: number | null;
}

export interface HardwareHealthSnapshot {
  collected_at: string;
  cpu_thermal: ThermalSensorReading;
  battery: BatteryHealth;
  storage_drives: StorageHealthItem[];
  gpu_vendor_summary: string;
  notes: string[];
}

export interface PerformanceInsight {
  id: string;
  category: "memory" | "cpu" | "disk" | "gpu" | "thermals" | "events";
  severity: "ok" | "warning" | "critical";
  title: string;
  observation: string;
  root_cause: string;
  confidence: "high" | "medium" | "low";
  recommended_action_id?: string | null;
  recommended_label?: string | null;
  recommended_params?: Record<string, unknown>;
}

export interface PerformanceIntelligenceResponse {
  analyzed_minutes: number;
  sample_count: number;
  workload_classification: string;
  summary: string;
  insights: PerformanceInsight[];
}

export interface BenchmarkRun {
  id: string;
  created_at: string;
  label: string;
  power_plan: string;
  cpu_ops_per_sec: number;
  memory_bandwidth_mbps: number;
  memory_latency_ns: number;
  disk_write_mbps: number;
  disk_read_mbps: number;
  ui_responsiveness_ms: number;
  composite_score: number;
  conditions: Record<string, unknown>;
}

export interface DevStorageItem {
  id: string;
  kind: string;
  name: string;
  path: string;
  size_mb: number;
  age_days: number;
  safe_to_clean: boolean;
  note: string;
}

export interface DevStorageResponse {
  scanned_roots: string[];
  total_mb: number;
  items: DevStorageItem[];
}

declare global {
  interface Window {
    voiderDesktop?: {
      isDesktop: boolean;
      minimize: () => Promise<void>;
      toggleMaximize: () => Promise<boolean>;
      closeToTray: () => Promise<void>;
      openHud: () => Promise<void>;
      hideHud: () => Promise<void>;
      openDashboard: () => Promise<void>;
      quit: () => Promise<void>;
      getSessionToken: () => Promise<string>;
      getLoginPreference: () => Promise<boolean>;
      setLoginPreference: (enabled: boolean) => Promise<boolean>;
      runElevatedAction: (
        actionId: string,
        params?: Record<string, unknown>
      ) => Promise<{ ok: boolean; exitCode?: number; error?: string }>;
      runElevatedStandbyFlush: () => Promise<{ ok: boolean; exitCode?: number; error?: string }>;
      onHudOpened: (cb: () => void) => () => void;
      onHudStartListening: (cb: () => void) => () => void;
      onHudStopAndSubmit: (cb: () => void) => () => void;
      onHudBlur: (cb: () => void) => () => void;
    };
  }
}
