from contextlib import asynccontextmanager
import hmac
import json
from typing import Any, Optional

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from .auditor import audit_pc_settings, scan_windows_event_logs
from .benchmark import get_benchmark_history, run_micro_benchmark
from .config import (
    MODE_PROFILES,
    SESSION_TOKEN,
    get_gemini_api_key,
    get_gemini_model,
    save_user_gemini_key,
)
from .db import add_whitelist, get_whitelist, init_db, list_reports, list_rollbacks, remove_whitelist
from .hardware_health import collect_hardware_health
from .intelligence import analyze_performance_intelligence
from .models import (
    ApiKeyRequest,
    ApplyOptimizationsRequest,
    BenchmarkRequest,
    BenchmarkRun,
    CacheScanResponse,
    ChatTurn,
    DefenderStatusResponse,
    DeleteFilesRequest,
    DevStorageResponse,
    DiskScanStatus,
    DuplicatesResponse,
    ExecuteActionRequest,
    ExecutePlanRequest,
    ExecutionResult,
    FlightRecorderPoint,
    HardwareHealthSnapshot,
    InstalledAppItem,
    LargeFilesResponse,
    LogsAuditResponse,
    NlpQueryRequest,
    NlpResponse,
    OperationHistoryItem,
    OptimizationToggle,
    PerformanceIntelligenceResponse,
    PlanExecutionResponse,
    PrivacyScanResponse,
    RollbackEntry,
    SettingsAuditResponse,
    StartupToggleRequest,
    SystemReport,
    TelemetrySnapshot,
    UninstallAppRequest,
    VisibleDiffItem,
)
from .nlp import handle_nlp_query, handle_voice_query
from .optimizer import clean_selected_caches, execute_action, get_defender_status, scan_cleanable_caches, undo_rollback
from .report import generate_system_report
from .storage_tools import (
    UNDOABLE_ACTION_TYPES,
    apply_optimization_toggles,
    cancel_disk_scan,
    clean_privacy_targets,
    delete_files_safe,
    get_disk_scan_status,
    get_operation_history,
    get_optimization_toggles,
    launch_app_uninstaller,
    list_installed_apps,
    scan_dev_storage,
    scan_duplicate_files,
    scan_large_files,
    scan_privacy_targets,
    start_disk_scan,
    toggle_startup_item,
)
from .telemetry import collector


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    collector.start()
    try:
        yield
    finally:
        collector.stop()


def require_session_token(x_voider_token: Optional[str] = Header(default=None)) -> None:
    # Always fail closed: missing server token or missing/mismatched client header returns 401.
    if not SESSION_TOKEN or not x_voider_token or not hmac.compare_digest(x_voider_token, SESSION_TOKEN):
        raise HTTPException(status_code=401, detail="Invalid or missing Voider session token.")


app = FastAPI(
    title="Voider Win32 Telemetry & Optimization Core",
    version="2.0.0",
    lifespan=lifespan,
)

# Strictly scope CORS to local Electron & Vite dev origins (never wildcard)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:18420",
        "file://",
        "null",
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-Voider-Token"],
)


class CacheCleanRequest(BaseModel):
    target_ids: list[str]
    confirmed: bool = False


class WhitelistRequest(BaseModel):
    process_name: str


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "voider-core",
        "gemini_configured": bool(get_gemini_api_key()),
        "gemini_model": get_gemini_model(),
        "auth_required": bool(SESSION_TOKEN),
    }


@app.post("/api/settings/api-key", dependencies=[Depends(require_session_token)])
def set_api_key(req: ApiKeyRequest) -> dict[str, Any]:
    if not req.confirmed:
        raise HTTPException(status_code=400, detail="Explicit confirmation required.")
    save_user_gemini_key(req.api_key)
    return {"ok": True, "gemini_configured": bool(get_gemini_api_key())}


@app.get("/api/telemetry", response_model=TelemetrySnapshot, dependencies=[Depends(require_session_token)])
def get_telemetry() -> TelemetrySnapshot:
    return collector.get_latest()


@app.get("/api/flight-recorder", response_model=list[FlightRecorderPoint], dependencies=[Depends(require_session_token)])
def get_flight_recorder(minutes: int = 15) -> list[FlightRecorderPoint]:
    return collector.get_flight_recorder(minutes=minutes)


@app.get("/api/hardware/health", response_model=HardwareHealthSnapshot, dependencies=[Depends(require_session_token)])
def api_hardware_health() -> HardwareHealthSnapshot:
    return collect_hardware_health()


@app.get("/api/intelligence", response_model=PerformanceIntelligenceResponse, dependencies=[Depends(require_session_token)])
def api_performance_intelligence(minutes: int = 15) -> PerformanceIntelligenceResponse:
    return analyze_performance_intelligence(minutes=minutes)


@app.post("/api/benchmark/run", response_model=BenchmarkRun, dependencies=[Depends(require_session_token)])
def api_run_benchmark(req: BenchmarkRequest) -> BenchmarkRun:
    if not req.confirmed:
        raise HTTPException(status_code=400, detail="Explicit confirmation required.")
    return run_micro_benchmark(label=req.label)


@app.get("/api/benchmark/history", response_model=list[BenchmarkRun], dependencies=[Depends(require_session_token)])
def api_benchmark_history(limit: int = 20) -> list[BenchmarkRun]:
    return get_benchmark_history(limit=limit)


@app.get("/api/logs", response_model=LogsAuditResponse, dependencies=[Depends(require_session_token)])
def get_logs(hours: int = 48) -> LogsAuditResponse:
    return scan_windows_event_logs(hours=hours)


@app.get("/api/settings", response_model=SettingsAuditResponse, dependencies=[Depends(require_session_token)])
def get_settings() -> SettingsAuditResponse:
    return audit_pc_settings()


@app.post("/api/report/generate", response_model=SystemReport, dependencies=[Depends(require_session_token)])
def create_report() -> SystemReport:
    return generate_system_report()


@app.get("/api/reports", response_model=list[SystemReport], dependencies=[Depends(require_session_token)])
def get_saved_reports() -> list[SystemReport]:
    rows = list_reports(limit=12)
    return [SystemReport(**json.loads(r["report_json"])) for r in rows]


@app.get("/api/caches/scan", response_model=CacheScanResponse, dependencies=[Depends(require_session_token)])
def get_cache_scan() -> CacheScanResponse:
    return scan_cleanable_caches()


@app.get("/api/defender/status", response_model=DefenderStatusResponse, dependencies=[Depends(require_session_token)])
def api_defender_status() -> DefenderStatusResponse:
    return get_defender_status()


@app.post("/api/caches/clean", response_model=ExecutionResult, dependencies=[Depends(require_session_token)])
def post_cache_clean(req: CacheCleanRequest) -> ExecutionResult:
    if not req.confirmed:
        raise HTTPException(status_code=400, detail="Explicit confirmation required to clean caches.")
    return clean_selected_caches(req.target_ids)


@app.get("/api/profiles", dependencies=[Depends(require_session_token)])
def get_profiles() -> list[dict[str, Any]]:
    return list(MODE_PROFILES.values())


@app.post("/api/optimize/action", response_model=ExecutionResult, dependencies=[Depends(require_session_token)])
def post_optimize_action(req: ExecuteActionRequest) -> ExecutionResult:
    if not req.confirmed:
        raise HTTPException(status_code=400, detail="Explicit confirmation required.")
    return execute_action(req.action_id, req.params)


@app.post("/api/optimize/plan", response_model=list[ExecutionResult], dependencies=[Depends(require_session_token)])
def post_optimize_plan(req: ExecutePlanRequest) -> list[ExecutionResult]:
    if not req.confirmed:
        raise HTTPException(status_code=400, detail="Explicit plan confirmation required.")
    results: list[ExecutionResult] = []
    for item in req.items:
        results.append(execute_action(item.action_id, item.params))
    return results


@app.get("/api/whitelist", response_model=list[str], dependencies=[Depends(require_session_token)])
def api_get_whitelist() -> list[str]:
    return get_whitelist()


@app.post("/api/whitelist", response_model=list[str], dependencies=[Depends(require_session_token)])
def api_add_whitelist(req: WhitelistRequest) -> list[str]:
    return add_whitelist(req.process_name)


@app.delete("/api/whitelist/{process_name}", response_model=list[str], dependencies=[Depends(require_session_token)])
def api_del_whitelist(process_name: str) -> list[str]:
    return remove_whitelist(process_name)


@app.get("/api/rollbacks", response_model=list[RollbackEntry], dependencies=[Depends(require_session_token)])
def api_rollbacks() -> list[RollbackEntry]:
    rows = list_rollbacks(limit=30)
    return [
        RollbackEntry(
            id=r["id"],
            created_at=r["created_at"],
            action_type=r["action_type"],
            target=r["target"],
            summary=r["summary"],
            undone=bool(r["undone"]),
            can_undo=not bool(r["undone"]) and r["action_type"] in UNDOABLE_ACTION_TYPES,
        )
        for r in rows
    ]


@app.post("/api/rollback/{rollback_id}", response_model=ExecutionResult, dependencies=[Depends(require_session_token)])
def api_undo_rollback(rollback_id: int) -> ExecutionResult:
    return undo_rollback(rollback_id)


@app.post("/api/optimize/plan-with-diff", response_model=PlanExecutionResponse, dependencies=[Depends(require_session_token)])
def post_optimize_plan_with_diff(req: ExecutePlanRequest) -> PlanExecutionResponse:
    if not req.confirmed:
        raise HTTPException(status_code=400, detail="Explicit plan confirmation required.")
    before_snap = collector.get_latest()
    before_settings = audit_pc_settings()
    results: list[ExecutionResult] = []
    for item in req.items:
        results.append(execute_action(item.action_id, item.params))
    after_snap = collector.get_latest()
    after_settings = audit_pc_settings()

    diffs: list[VisibleDiffItem] = []
    ram_delta = round(after_snap.memory.used_gb - before_snap.memory.used_gb, 2)
    total_reclaimed_ram = round(sum(r.reclaimed_ram_mb for r in results), 1)
    total_reclaimed_disk = round(sum(r.reclaimed_disk_mb for r in results), 1)

    if total_reclaimed_ram > 0 or abs(ram_delta) >= 0.05:
        diffs.append(
            VisibleDiffItem(
                metric="Active RAM Used",
                before=f"{before_snap.memory.used_gb:.2f} GB ({before_snap.memory.usage_percent:.0f}%)",
                after=f"{after_snap.memory.used_gb:.2f} GB ({after_snap.memory.usage_percent:.0f}%)",
                delta=f"-{total_reclaimed_ram:.0f} MB" if total_reclaimed_ram > 0 else f"{ram_delta:+.2f} GB",
                improved=True,
                navigate_to="optimizer",
            )
        )
    if total_reclaimed_disk > 0:
        diffs.append(
            VisibleDiffItem(
                metric="Disk Space Reclaimed",
                before="Before cleanup",
                after=f"+{total_reclaimed_disk:.1f} MB free",
                delta=f"+{total_reclaimed_disk:.1f} MB",
                improved=True,
                navigate_to="optimizer",
            )
        )
    if before_settings.power_plan != after_settings.power_plan:
        diffs.append(
            VisibleDiffItem(
                metric="Windows Power Plan",
                before=before_settings.power_plan,
                after=after_settings.power_plan,
                delta="Switched",
                improved=True,
                navigate_to="diagnostics",
            )
        )
    if not diffs:
        ok_count = sum(1 for r in results if r.ok)
        diffs.append(
            VisibleDiffItem(
                metric="Actions Applied",
                before="Pending",
                after=f"{ok_count}/{len(results)} completed",
                delta="Verified",
                improved=ok_count > 0,
                navigate_to="history",
            )
        )
    return PlanExecutionResponse(
        results=results,
        diffs=diffs,
        summary=" ".join(r.message for r in results),
    )


@app.post("/api/nlp/query", response_model=NlpResponse, dependencies=[Depends(require_session_token)])
async def api_nlp_query(req: NlpQueryRequest) -> NlpResponse:
    return await handle_nlp_query(req.query, req.history)


@app.post("/api/nlp/voice", response_model=NlpResponse, dependencies=[Depends(require_session_token)])
async def api_nlp_voice(
    audio: UploadFile = File(...),
    mime_type: str = Form("audio/webm"),
    history_json: str = Form("[]"),
) -> NlpResponse:
    data = await audio.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty audio payload.")
    hist: list[ChatTurn] = []
    try:
        raw_h = json.loads(history_json or "[]")
        if isinstance(raw_h, list):
            hist = [ChatTurn(**x) for x in raw_h if isinstance(x, dict)]
    except Exception:
        hist = []
    return await handle_voice_query(data, mime_type or audio.content_type or "audio/webm", hist)


# --- Disk Space Analysis Endpoints ---


@app.post("/api/disk/scan/start", response_model=DiskScanStatus, dependencies=[Depends(require_session_token)])
def api_disk_scan_start(drive: str = "C:\\", max_depth: int = 3) -> DiskScanStatus:
    return start_disk_scan(drive=drive, max_depth=max_depth)


@app.get("/api/disk/scan/status", response_model=DiskScanStatus, dependencies=[Depends(require_session_token)])
def api_disk_scan_status(scan_id: str | None = None) -> DiskScanStatus:
    return get_disk_scan_status(scan_id=scan_id)


@app.post("/api/disk/scan/cancel", response_model=DiskScanStatus, dependencies=[Depends(require_session_token)])
def api_disk_scan_cancel(scan_id: str | None = None) -> DiskScanStatus:
    return cancel_disk_scan(scan_id=scan_id)


# --- Large Files, Duplicates, Developer Storage & Safe Delete ---


@app.get("/api/storage/large-files", response_model=LargeFilesResponse, dependencies=[Depends(require_session_token)])
def api_large_files(root_path: str | None = None, min_size_mb: float = 100.0) -> LargeFilesResponse:
    return scan_large_files(root_path=root_path, min_size_mb=min_size_mb)


@app.get("/api/storage/duplicates", response_model=DuplicatesResponse, dependencies=[Depends(require_session_token)])
def api_duplicates(root_path: str | None = None, min_size_mb: float = 1.0) -> DuplicatesResponse:
    return scan_duplicate_files(root_path=root_path, min_size_mb=min_size_mb)


@app.get("/api/storage/dev", response_model=DevStorageResponse, dependencies=[Depends(require_session_token)])
def api_dev_storage() -> DevStorageResponse:
    return scan_dev_storage()


@app.post("/api/storage/delete-files", response_model=ExecutionResult, dependencies=[Depends(require_session_token)])
def api_delete_files(req: DeleteFilesRequest) -> ExecutionResult:
    if not req.confirmed:
        raise HTTPException(status_code=400, detail="Explicit confirmation required.")
    return delete_files_safe(req.paths, use_recycle_bin=req.use_recycle_bin)


# --- Privacy Cleanup ---


@app.get("/api/privacy/scan", response_model=PrivacyScanResponse, dependencies=[Depends(require_session_token)])
def api_privacy_scan() -> PrivacyScanResponse:
    return scan_privacy_targets()


@app.post("/api/privacy/clean", response_model=ExecutionResult, dependencies=[Depends(require_session_token)])
def api_privacy_clean(req: CacheCleanRequest) -> ExecutionResult:
    if not req.confirmed:
        raise HTTPException(status_code=400, detail="Explicit confirmation required for privacy cleanup.")
    return clean_privacy_targets(req.target_ids)


# --- Categorized System Optimization Toggles ---


@app.get("/api/optimizations", response_model=list[OptimizationToggle], dependencies=[Depends(require_session_token)])
def api_get_optimizations() -> list[OptimizationToggle]:
    return get_optimization_toggles()


@app.post("/api/optimizations/apply", response_model=PlanExecutionResponse, dependencies=[Depends(require_session_token)])
def api_apply_optimizations(req: ApplyOptimizationsRequest) -> PlanExecutionResponse:
    if not req.confirmed:
        raise HTTPException(status_code=400, detail="Explicit confirmation required.")
    res, diffs = apply_optimization_toggles(req.changes)
    return PlanExecutionResponse(results=[res], diffs=diffs, summary=res.message)


# --- Startup Toggle & App Uninstaller ---


@app.post("/api/startup/toggle", response_model=ExecutionResult, dependencies=[Depends(require_session_token)])
def api_toggle_startup(req: StartupToggleRequest) -> ExecutionResult:
    if not req.confirmed:
        raise HTTPException(status_code=400, detail="Explicit confirmation required.")
    return toggle_startup_item(req.name, req.location, req.enable)


@app.get("/api/apps", response_model=list[InstalledAppItem], dependencies=[Depends(require_session_token)])
def api_list_apps() -> list[InstalledAppItem]:
    return list_installed_apps()


@app.post("/api/apps/uninstall", response_model=ExecutionResult, dependencies=[Depends(require_session_token)])
def api_uninstall_app(req: UninstallAppRequest) -> ExecutionResult:
    if not req.confirmed:
        raise HTTPException(status_code=400, detail="Explicit confirmation required.")
    return launch_app_uninstaller(req.app_id)


# --- Unified Operation History ---


@app.get("/api/history", response_model=list[OperationHistoryItem], dependencies=[Depends(require_session_token)])
def api_operation_history(limit: int = 50) -> list[OperationHistoryItem]:
    return get_operation_history(limit=limit)
