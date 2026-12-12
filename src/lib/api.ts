import type {
  ActionPlanItem,
  CacheScanResponse,
  ChatTurn,
  DefenderStatusResponse,
  DiskScanStatus,
  DuplicatesResponse,
  ExecutionResult,
  FlightRecorderPoint,
  InstalledAppItem,
  LargeFilesResponse,
  LogsAuditResponse,
  ModeProfile,
  NlpResponse,
  OperationHistoryItem,
  OptimizationToggle,
  PlanExecutionResponse,
  PrivacyScanResponse,
  RollbackEntry,
  SettingsAuditResponse,
  SystemReport,
  TelemetrySnapshot,
} from "../types/voider";

const API_BASE =
  typeof window !== "undefined" && window.location.protocol === "file:"
    ? "http://127.0.0.1:18420/api"
    : "/api";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...(init?.headers || {}),
    },
  });
  if (!res.ok) {
    const msg = await res.text();
    throw new Error(msg || `Request failed (${res.status})`);
  }
  return (await res.json()) as T;
}

export const api = {
  health: () => request<{ status: string; gemini_configured: boolean; gemini_model: string }>("/health"),
  telemetry: () => request<TelemetrySnapshot>("/telemetry"),
  flightRecorder: (minutes = 15) => request<FlightRecorderPoint[]>(`/flight-recorder?minutes=${minutes}`),
  logs: (hours = 48) => request<LogsAuditResponse>(`/logs?hours=${hours}`),
  settings: () => request<SettingsAuditResponse>("/settings"),
  generateReport: () => request<SystemReport>("/report/generate", { method: "POST" }),
  reports: () => request<SystemReport[]>("/reports"),
  scanCaches: () => request<CacheScanResponse>("/caches/scan"),
  defenderStatus: () => request<DefenderStatusResponse>("/defender/status"),
  cleanCaches: (target_ids: string[]) =>
    request<ExecutionResult>("/caches/clean", {
      method: "POST",
      body: JSON.stringify({ target_ids }),
    }),
  profiles: () => request<ModeProfile[]>("/profiles"),
  executeAction: (action_id: string, params: Record<string, unknown> = {}) =>
    request<ExecutionResult>("/optimize/action", {
      method: "POST",
      body: JSON.stringify({ action_id, params, confirmed: true }),
    }),
  executePlan: (items: ActionPlanItem[]) =>
    request<ExecutionResult[]>("/optimize/plan", {
      method: "POST",
      body: JSON.stringify({ items, confirmed: true }),
    }),
  executePlanWithDiff: (items: ActionPlanItem[]) =>
    request<PlanExecutionResponse>("/optimize/plan-with-diff", {
      method: "POST",
      body: JSON.stringify({ items, confirmed: true }),
    }),
  whitelist: () => request<string[]>("/whitelist"),
  addWhitelist: (process_name: string) =>
    request<string[]>("/whitelist", {
      method: "POST",
      body: JSON.stringify({ process_name }),
    }),
  removeWhitelist: (process_name: string) =>
    request<string[]>(`/whitelist/${encodeURIComponent(process_name)}`, { method: "DELETE" }),
  rollbacks: () => request<RollbackEntry[]>("/rollbacks"),
  undoRollback: (id: number) => request<ExecutionResult>(`/rollback/${id}`, { method: "POST" }),
  nlpQuery: (query: string, history: ChatTurn[] = []) =>
    request<NlpResponse>("/nlp/query", {
      method: "POST",
      body: JSON.stringify({ query, history }),
    }),
  nlpVoice: (audioBlob: Blob, mimeType = "audio/webm", history: ChatTurn[] = []) => {
    const form = new FormData();
    form.append("audio", audioBlob, "command.webm");
    form.append("mime_type", mimeType);
    form.append("history_json", JSON.stringify(history));
    return request<NlpResponse>("/nlp/voice", {
      method: "POST",
      body: form,
    });
  },
  // Disk Space Analysis
  startDiskScan: (drive = "C:\\", maxDepth = 3) =>
    request<DiskScanStatus>(`/disk/scan/start?drive=${encodeURIComponent(drive)}&max_depth=${maxDepth}`, {
      method: "POST",
    }),
  diskScanStatus: (scanId?: string) =>
    request<DiskScanStatus>(scanId ? `/disk/scan/status?scan_id=${encodeURIComponent(scanId)}` : "/disk/scan/status"),
  cancelDiskScan: (scanId?: string) =>
    request<DiskScanStatus>(scanId ? `/disk/scan/cancel?scan_id=${encodeURIComponent(scanId)}` : "/disk/scan/cancel", {
      method: "POST",
    }),
  // Large Files & Duplicates
  largeFiles: (rootPath?: string, minSizeMb = 100) => {
    const qs = new URLSearchParams({ min_size_mb: String(minSizeMb) });
    if (rootPath) qs.set("root_path", rootPath);
    return request<LargeFilesResponse>(`/storage/large-files?${qs.toString()}`);
  },
  duplicates: (rootPath?: string, minSizeMb = 1) => {
    const qs = new URLSearchParams({ min_size_mb: String(minSizeMb) });
    if (rootPath) qs.set("root_path", rootPath);
    return request<DuplicatesResponse>(`/storage/duplicates?${qs.toString()}`);
  },
  deleteFiles: (paths: string[], useRecycleBin = true) =>
    request<ExecutionResult>("/storage/delete-files", {
      method: "POST",
      body: JSON.stringify({ paths, use_recycle_bin: useRecycleBin, confirmed: true }),
    }),
  // Privacy Cleanup
  scanPrivacy: () => request<PrivacyScanResponse>("/privacy/scan"),
  cleanPrivacy: (targetIds: string[]) =>
    request<ExecutionResult>("/privacy/clean", {
      method: "POST",
      body: JSON.stringify({ target_ids: targetIds }),
    }),
  // System Optimization Toggles
  optimizations: () => request<OptimizationToggle[]>("/optimizations"),
  applyOptimizations: (changes: Record<string, boolean>) =>
    request<PlanExecutionResponse>("/optimizations/apply", {
      method: "POST",
      body: JSON.stringify({ changes, confirmed: true }),
    }),
  // Startup & Apps
  toggleStartup: (name: string, location: string, enable: boolean) =>
    request<ExecutionResult>("/startup/toggle", {
      method: "POST",
      body: JSON.stringify({ name, location, enable, confirmed: true }),
    }),
  installedApps: () => request<InstalledAppItem[]>("/apps"),
  uninstallApp: (appId: string) =>
    request<ExecutionResult>("/apps/uninstall", {
      method: "POST",
      body: JSON.stringify({ app_id: appId, confirmed: true }),
    }),
  // Operation History
  history: (limit = 50) => request<OperationHistoryItem[]>(`/history?limit=${limit}`),
};
