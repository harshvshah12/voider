from contextlib import asynccontextmanager
import json
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from .auditor import audit_pc_settings, scan_windows_event_logs
from .config import GEMINI_API_KEY, GEMINI_MODEL, MODE_PROFILES
from .db import add_whitelist, get_whitelist, init_db, list_reports, list_rollbacks, remove_whitelist
from .models import (
    ApplyOptimizationsRequest,
    CacheScanResponse,
    ChatTurn,
    DefenderStatusResponse,
    DeleteFilesRequest,
    DiskScanStatus,
    DuplicatesResponse,
    ExecuteActionRequest,
    ExecutePlanRequest,
    ExecutionResult,
    FlightRecorderPoint,
    InstalledAppItem,
    LargeFilesResponse,
    LogsAuditResponse,
    NlpQueryRequest,
    NlpResponse,
    OperationHistoryItem,
    OptimizationToggle,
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
    apply_optimization_toggles,
    cancel_disk_scan,
    clean_privacy_targets,
    delete_files_safe,
    get_disk_scan_status,
    get_operation_history,
    get_optimization_toggles,
    launch_app_uninstaller,
    list_installed_apps,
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


app = FastAPI(
    title="Voider Win32 Telemetry & Optimization Core",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class CacheCleanRequest(BaseModel):
    target_ids: list[str]


class WhitelistRequest(BaseModel):
    process_name: str


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "voider-core",
        "gemini_configured": bool(GEMINI_API_KEY),
        "gemini_model": GEMINI_MODEL,
    }


@app.get("/api/telemetry", response_model=TelemetrySnapshot)
def get_telemetry() -> TelemetrySnapshot:
    return collector.get_latest()


@app.get("/api/flight-recorder", response_model=list[FlightRecorderPoint])
def get_flight_recorder(minutes: int = 15) -> list[FlightRecorderPoint]:
    return collector.get_flight_recorder(minutes=minutes)


@app.get("/api/logs", response_model=LogsAuditResponse)
def get_logs(hours: int = 48) -> LogsAuditResponse:
    return scan_windows_event_logs(hours=hours)


@app.get("/api/settings", response_model=SettingsAuditResponse)
def get_settings() -> SettingsAuditResponse:
    return audit_pc_settings()


@app.post("/api/report/generate", response_model=SystemReport)
def create_report() -> SystemReport:
    return generate_system_report()


@app.get("/api/reports", response_model=list[SystemReport])
def get_saved_reports() -> list[SystemReport]:
    rows = list_reports(limit=12)
    return [SystemReport(**json.loads(r["report_json"])) for r in rows]


@app.get("/api/caches/scan", response_model=CacheScanResponse)
def get_cache_scan() -> CacheScanResponse:
    return scan_cleanable_caches()


@app.get("/api/defender/status", response_model=DefenderStatusResponse)
def api_defender_status() -> DefenderStatusResponse:
    return get_defender_status()


@app.post("/api/caches/clean", response_model=ExecutionResult)
def post_cache_clean(req: CacheCleanRequest) -> ExecutionResult:
    return clean_selected_caches(req.target_ids)


@app.get("/api/profiles")
def get_profiles() -> list[dict[str, Any]]:
    return list(MODE_PROFILES.values())


@app.post("/api/optimize/action", response_model=ExecutionResult)
def post_optimize_action(req: ExecuteActionRequest) -> ExecutionResult:
    if not req.confirmed:
        raise HTTPException(status_code=400, detail="Explicit confirmation required.")
    return execute_action(req.action_id, req.params)


@app.post("/api/optimize/plan", response_model=list[ExecutionResult])
def post_optimize_plan(req: ExecutePlanRequest) -> list[ExecutionResult]:
    if not req.confirmed:
        raise HTTPException(status_code=400, detail="Explicit plan confirmation required.")
    results: list[ExecutionResult] = []
    for item in req.items:
        results.append(execute_action(item.action_id, item.params))
    return results


@app.get("/api/whitelist", response_model=list[str])
def api_get_whitelist() -> list[str]:
    return get_whitelist()


@app.post("/api/whitelist", response_model=list[str])
def api_add_whitelist(req: WhitelistRequest) -> list[str]:
    return add_whitelist(req.process_name)


@app.delete("/api/whitelist/{process_name}", response_model=list[str])
def api_del_whitelist(process_name: str) -> list[str]:
    return remove_whitelist(process_name)


@app.get("/api/rollbacks", response_model=list[RollbackEntry])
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
            can_undo=not bool(r["undone"]) and r["action_type"] in {"power_plan", "eco_qos", "startup_item", "game_mode"},
        )
        for r in rows
    ]


@app.post("/api/rollback/{rollback_id}", response_model=ExecutionResult)
def api_undo_rollback(rollback_id: int) -> ExecutionResult:
    return undo_rollback(rollback_id)


@app.post("/api/optimize/plan-with-diff", response_model=PlanExecutionResponse)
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


@app.post("/api/nlp/query", response_model=NlpResponse)
async def api_nlp_query(req: NlpQueryRequest) -> NlpResponse:
    return await handle_nlp_query(req.query, req.history)


@app.post("/api/nlp/voice", response_model=NlpResponse)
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


@app.post("/api/disk/scan/start", response_model=DiskScanStatus)
def api_disk_scan_start(drive: str = "C:\\", max_depth: int = 3) -> DiskScanStatus:
    return start_disk_scan(drive=drive, max_depth=max_depth)


@app.get("/api/disk/scan/status", response_model=DiskScanStatus)
def api_disk_scan_status(scan_id: str | None = None) -> DiskScanStatus:
    return get_disk_scan_status(scan_id=scan_id)


@app.post("/api/disk/scan/cancel", response_model=DiskScanStatus)
def api_disk_scan_cancel(scan_id: str | None = None) -> DiskScanStatus:
    return cancel_disk_scan(scan_id=scan_id)


# --- Large Files, Duplicates & Safe Delete ---


@app.get("/api/storage/large-files", response_model=LargeFilesResponse)
def api_large_files(root_path: str | None = None, min_size_mb: float = 100.0) -> LargeFilesResponse:
    return scan_large_files(root_path=root_path, min_size_mb=min_size_mb)


@app.get("/api/storage/duplicates", response_model=DuplicatesResponse)
def api_duplicates(root_path: str | None = None, min_size_mb: float = 1.0) -> DuplicatesResponse:
    return scan_duplicate_files(root_path=root_path, min_size_mb=min_size_mb)


@app.post("/api/storage/delete-files", response_model=ExecutionResult)
def api_delete_files(req: DeleteFilesRequest) -> ExecutionResult:
    if not req.confirmed:
        raise HTTPException(status_code=400, detail="Explicit confirmation required.")
    return delete_files_safe(req.paths, use_recycle_bin=req.use_recycle_bin)


# --- Privacy Cleanup ---


@app.get("/api/privacy/scan", response_model=PrivacyScanResponse)
def api_privacy_scan() -> PrivacyScanResponse:
    return scan_privacy_targets()


@app.post("/api/privacy/clean", response_model=ExecutionResult)
def api_privacy_clean(req: CacheCleanRequest) -> ExecutionResult:
    return clean_privacy_targets(req.target_ids)


# --- Categorized System Optimization Toggles ---


@app.get("/api/optimizations", response_model=list[OptimizationToggle])
def api_get_optimizations() -> list[OptimizationToggle]:
    return get_optimization_toggles()


@app.post("/api/optimizations/apply", response_model=PlanExecutionResponse)
def api_apply_optimizations(req: ApplyOptimizationsRequest) -> PlanExecutionResponse:
    if not req.confirmed:
        raise HTTPException(status_code=400, detail="Explicit confirmation required.")
    res, diffs = apply_optimization_toggles(req.changes)
    return PlanExecutionResponse(results=[res], diffs=diffs, summary=res.message)


# --- Startup Toggle & App Uninstaller ---


@app.post("/api/startup/toggle", response_model=ExecutionResult)
def api_toggle_startup(req: StartupToggleRequest) -> ExecutionResult:
    if not req.confirmed:
        raise HTTPException(status_code=400, detail="Explicit confirmation required.")
    return toggle_startup_item(req.name, req.location, req.enable)


@app.get("/api/apps", response_model=list[InstalledAppItem])
def api_list_apps() -> list[InstalledAppItem]:
    return list_installed_apps()


@app.post("/api/apps/uninstall", response_model=ExecutionResult)
def api_uninstall_app(req: UninstallAppRequest) -> ExecutionResult:
    if not req.confirmed:
        raise HTTPException(status_code=400, detail="Explicit confirmation required.")
    return launch_app_uninstaller(req.app_id)


# --- Unified Operation History ---


@app.get("/api/history", response_model=list[OperationHistoryItem])
def api_operation_history(limit: int = 50) -> list[OperationHistoryItem]:
    return get_operation_history(limit=limit)
