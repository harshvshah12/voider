import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import subprocess
import threading
import time
from typing import Any, Optional
import uuid
import winreg

import psutil

from .db import list_command_history, list_rollbacks, record_rollback
from .models import (
    DevStorageItem,
    DevStorageResponse,
    DiskScanStatus,
    DiskTreeNode,
    DuplicateFileItem,
    DuplicateGroup,
    DuplicatesResponse,
    ExecutionResult,
    InstalledAppItem,
    LargeFileItem,
    LargeFilesResponse,
    OperationHistoryItem,
    PrivacyScanResponse,
    PrivacyTarget,
    OptimizationToggle,
    VisibleDiffItem,
)
from .startup_service import toggle_startup_entry

# --- Safety Guards (Dynamic OS path discovery + Scan-Approved Deletion Registry) ---

def _build_protected_prefixes() -> tuple[str, ...]:
    sys_drive = os.environ.get("SystemDrive", "C:")
    win_dir = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or f"{sys_drive}\\Windows"
    pf = os.environ.get("ProgramFiles") or f"{sys_drive}\\Program Files"
    pf86 = os.environ.get("ProgramFiles(x86)") or f"{sys_drive}\\Program Files (x86)"
    progdata = os.environ.get("ProgramData") or f"{sys_drive}\\ProgramData"
    raw = [
        win_dir,
        pf,
        pf86,
        os.path.join(progdata, "Microsoft"),
        f"{sys_drive}\\$Recycle.Bin",
        f"{sys_drive}\\System Volume Information",
    ]
    return tuple(str(Path(p)).rstrip("\\").lower() for p in raw if p)


PROTECTED_PATH_PREFIXES = _build_protected_prefixes()
_APPROVED_DELETE_LOCK = threading.Lock()
_APPROVED_DELETE_PATHS: set[str] = set()


def _register_approved_delete_paths(paths: list[str]) -> None:
    with _APPROVED_DELETE_LOCK:
        for p in paths:
            try:
                _APPROVED_DELETE_PATHS.add(str(Path(p).resolve()).lower())
            except OSError:
                continue
        # Cap memory usage cleanly
        if len(_APPROVED_DELETE_PATHS) > 15000:
            excess = len(_APPROVED_DELETE_PATHS) - 10000
            for item in list(_APPROVED_DELETE_PATHS)[:excess]:
                _APPROVED_DELETE_PATHS.discard(item)


def _is_protected_path(p: Path) -> bool:
    try:
        norm = str(p.resolve()).lower()
    except OSError:
        norm = str(p).lower()
    return any(norm == pref or norm.startswith(pref + "\\") for pref in PROTECTED_PATH_PREFIXES)


def _is_permitted_user_path(p: Path) -> bool:
    try:
        norm = str(p.resolve()).lower()
    except OSError:
        return False
    if _is_protected_path(p):
        return False
    home_norm = str(Path.home().resolve()).lower()
    temp_norm = str(Path(os.environ.get("TEMP", str(Path.home()))).resolve()).lower()
    # Allow user profile paths or non-system drive user paths that were explicitly scanned
    sys_drive = os.environ.get("SystemDrive", "C:").lower()
    if norm.startswith(home_norm + "\\") or norm.startswith(temp_norm + "\\"):
        return True
    return not norm.startswith(sys_drive + "\\")


def _send_to_recycle_bin(path_str: str) -> bool:
    """Uses Win32 SHFileOperationW with FOF_ALLOWUNDO to safely move a file to Recycle Bin."""
    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("wFunc", wintypes.UINT),
            ("pFrom", wintypes.LPCWSTR),
            ("pTo", wintypes.LPCWSTR),
            ("fFlags", wintypes.WORD),
            ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", wintypes.LPVOID),
            ("lpszProgressTitle", wintypes.LPCWSTR),
        ]

    FO_DELETE = 3
    FOF_SILENT = 0x0004
    FOF_NOCONFIRMATION = 0x0010
    FOF_ALLOWUNDO = 0x0040
    FOF_NOERRORUI = 0x0400

    op = SHFILEOPSTRUCTW()
    op.hwnd = None
    op.wFunc = FO_DELETE
    op.pFrom = path_str + "\0\0"
    op.pTo = None
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
    res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return res == 0 and not op.fAnyOperationsAborted


# --- 1. Async Disk Space Analyzer (Sunburst + Treemap + Folder Tree) ---

_DISK_SCAN_LOCK = threading.Lock()
_DISK_SCANS: dict[str, dict[str, Any]] = {}
_ACTIVE_SCAN_ID: Optional[str] = None


def _build_tree_node(
    path: Path,
    parent_total: int,
    depth: int,
    max_depth: int,
    state: dict[str, Any],
) -> tuple[int, int, Optional[DiskTreeNode]]:
    """Recursively scans a directory while updating live progress and honoring cancellation."""
    if state["cancel"]:
        return 0, 0, None

    total_bytes = 0
    file_count = 0
    child_nodes: list[DiskTreeNode] = []
    direct_files_bytes = 0
    direct_files_count = 0

    try:
        with os.scandir(path) as it:
            entries = list(it)
    except (PermissionError, OSError):
        return 0, 0, None

    sub_dirs: list[Path] = []
    for entry in entries:
        if state["cancel"]:
            return total_bytes, file_count, None
        try:
            if entry.is_symlink():
                continue
            if entry.is_file(follow_symlinks=False):
                sz = entry.stat(follow_symlinks=False).st_size
                total_bytes += sz
                file_count += 1
                direct_files_bytes += sz
                direct_files_count += 1
                state["files_checked"] += 1
                state["bytes_scanned"] += sz
                if state["files_checked"] % 250 == 0:
                    state["current_item"] = entry.path
            elif entry.is_dir(follow_symlinks=False):
                sub_dirs.append(Path(entry.path))
        except (PermissionError, OSError):
            continue

    for sub in sub_dirs:
        if state["cancel"]:
            break
        state["current_item"] = str(sub)
        if depth < max_depth:
            b, c, node = _build_tree_node(sub, 1, depth + 1, max_depth, state)
            total_bytes += b
            file_count += c
            if node is not None and b > 0:
                child_nodes.append(node)
        else:
            b, c = _fast_dir_size(sub, state)
            total_bytes += b
            file_count += c
            if b > 0:
                child_nodes.append(
                    DiskTreeNode(
                        name=sub.name or str(sub),
                        path=str(sub),
                        size_bytes=b,
                        size_gb=round(b / (1024 ** 3), 2),
                        percent=0.0,
                        file_count=c,
                        is_dir=True,
                        children=[],
                    )
                )

    if direct_files_bytes > 0 and depth < max_depth:
        child_nodes.append(
            DiskTreeNode(
                name="[Loose Files]",
                path=str(path),
                size_bytes=direct_files_bytes,
                size_gb=round(direct_files_bytes / (1024 ** 3), 2),
                percent=0.0,
                file_count=direct_files_count,
                is_dir=False,
                children=[],
            )
        )

    child_nodes.sort(key=lambda n: n.size_bytes, reverse=True)
    if len(child_nodes) > 22:
        top = child_nodes[:21]
        rest = child_nodes[21:]
        rest_bytes = sum(r.size_bytes for r in rest)
        rest_files = sum(r.file_count for r in rest)
        top.append(
            DiskTreeNode(
                name=f"[{len(rest)} smaller items]",
                path=str(path),
                size_bytes=rest_bytes,
                size_gb=round(rest_bytes / (1024 ** 3), 2),
                percent=0.0,
                file_count=rest_files,
                is_dir=True,
                children=[],
            )
        )
        child_nodes = top

    denom = max(1, total_bytes)
    for ch in child_nodes:
        ch.percent = round((ch.size_bytes / denom) * 100.0, 1)

    node = DiskTreeNode(
        name=path.name or str(path),
        path=str(path),
        size_bytes=total_bytes,
        size_gb=round(total_bytes / (1024 ** 3), 2),
        percent=100.0 if depth == 0 else round((total_bytes / max(1, parent_total)) * 100.0, 1),
        file_count=file_count,
        is_dir=True,
        children=child_nodes,
    )
    return total_bytes, file_count, node


def _fast_dir_size(path: Path, state: dict[str, Any]) -> tuple[int, int]:
    total_bytes = 0
    file_count = 0
    stack = [path]
    while stack:
        if state["cancel"]:
            break
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    if state["cancel"]:
                        break
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_file(follow_symlinks=False):
                            sz = entry.stat(follow_symlinks=False).st_size
                            total_bytes += sz
                            file_count += 1
                            state["files_checked"] += 1
                            state["bytes_scanned"] += sz
                            if state["files_checked"] % 400 == 0:
                                state["current_item"] = entry.path
                        elif entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                    except (PermissionError, OSError):
                        continue
        except (PermissionError, OSError):
            continue
    return total_bytes, file_count


def _assign_root_percents(node: DiskTreeNode, parent_bytes: int) -> None:
    node.percent = round((node.size_bytes / max(1, parent_bytes)) * 100.0, 1)
    for ch in node.children:
        _assign_root_percents(ch, node.size_bytes)


def start_disk_scan(drive: str = "C:\\", max_depth: int = 3) -> DiskScanStatus:
    global _ACTIVE_SCAN_ID
    target = Path(drive)
    if not target.exists():
        target = Path("C:\\")

    with _DISK_SCAN_LOCK:
        if _ACTIVE_SCAN_ID and _ACTIVE_SCAN_ID in _DISK_SCANS:
            _DISK_SCANS[_ACTIVE_SCAN_ID]["cancel"] = True

        scan_id = f"scan_{uuid.uuid4().hex[:8]}"
        state: dict[str, Any] = {
            "scan_id": scan_id,
            "drive": str(target),
            "status": "scanning",
            "current_item": str(target),
            "files_checked": 0,
            "bytes_scanned": 0,
            "started_at": time.monotonic(),
            "finished_at": None,
            "cancel": False,
            "error": None,
            "root": None,
        }
        _DISK_SCANS[scan_id] = state
        _ACTIVE_SCAN_ID = scan_id

    def _worker() -> None:
        try:
            total_b, _, root_node = _build_tree_node(target, 1, 0, max_depth, state)
            if state["cancel"]:
                state["status"] = "cancelled"
            else:
                if root_node:
                    _assign_root_percents(root_node, max(1, total_b))
                state["root"] = root_node
                state["status"] = "completed"
        except Exception as exc:
            state["status"] = "error"
            state["error"] = str(exc)
        finally:
            state["finished_at"] = time.monotonic()

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    return get_disk_scan_status(scan_id)


def get_disk_scan_status(scan_id: Optional[str] = None) -> DiskScanStatus:
    with _DISK_SCAN_LOCK:
        sid = scan_id or _ACTIVE_SCAN_ID
        if not sid or sid not in _DISK_SCANS:
            return DiskScanStatus(scan_id="none", drive="C:\\", status="idle")
        st = _DISK_SCANS[sid]
        end_t = st["finished_at"] if st["finished_at"] is not None else time.monotonic()
        elapsed = round(end_t - st["started_at"], 1)
        return DiskScanStatus(
            scan_id=st["scan_id"],
            drive=st["drive"],
            status=st["status"],
            current_item=st["current_item"],
            files_checked=st["files_checked"],
            bytes_scanned=st["bytes_scanned"],
            gb_scanned=round(st["bytes_scanned"] / (1024 ** 3), 2),
            elapsed_sec=elapsed,
            error=st["error"],
            root=st["root"],
        )


def cancel_disk_scan(scan_id: Optional[str] = None) -> DiskScanStatus:
    with _DISK_SCAN_LOCK:
        sid = scan_id or _ACTIVE_SCAN_ID
        if sid and sid in _DISK_SCANS:
            _DISK_SCANS[sid]["cancel"] = True
            if _DISK_SCANS[sid]["status"] == "scanning":
                _DISK_SCANS[sid]["status"] = "cancelled"
    return get_disk_scan_status(sid)


# --- 2. Large File Cleanup & Duplicate Cleanup ---

def _categorize_ext(ext: str) -> str:
    e = ext.lower()
    if e in {".mp4", ".mkv", ".mov", ".avi", ".webm"}:
        return "Video"
    if e in {".zip", ".rar", ".7z", ".tar", ".gz", ".iso"}:
        return "Archive / ISO"
    if e in {".exe", ".msi", ".msix"}:
        return "Installer"
    if e in {".gguf", ".safetensors", ".pt", ".pth", ".onnx", ".bin"}:
        return "AI Model"
    if e in {".log", ".dmp", ".tmp"}:
        return "Log / Dump"
    return "Other"


def scan_large_files(root_path: Optional[str] = None, min_size_mb: float = 100.0, max_results: int = 80) -> LargeFilesResponse:
    root = Path(root_path) if root_path else Path.home()
    if not root.exists():
        root = Path.home()

    min_bytes = int(min_size_mb * (1024 ** 2))
    found: list[LargeFileItem] = []
    scanned = 0
    stack = [root]

    while stack and scanned < 120000:
        cur = stack.pop()
        if _is_protected_path(cur):
            continue
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    if scanned >= 120000:
                        break
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_file(follow_symlinks=False):
                            scanned += 1
                            st = entry.stat(follow_symlinks=False)
                            if st.st_size >= min_bytes:
                                p = Path(entry.path)
                                mod = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat()
                                found.append(
                                    LargeFileItem(
                                        path=str(p),
                                        name=p.name,
                                        directory=str(p.parent),
                                        size_mb=round(st.st_size / (1024 ** 2), 1),
                                        extension=p.suffix.lower() or "file",
                                        modified_at=mod,
                                        category=_categorize_ext(p.suffix),
                                    )
                                )
                        elif entry.is_dir(follow_symlinks=False):
                            if entry.name.lower() not in {"node_modules", ".git", "__pycache__", "appdata"} or root_path:
                                stack.append(Path(entry.path))
                    except (PermissionError, OSError):
                        continue
        except (PermissionError, OSError):
            continue

    found.sort(key=lambda x: x.size_mb, reverse=True)
    total_matching_count = len(found)
    total_matching_mb = round(sum(i.size_mb for i in found), 1)
    items = found[:max_results]
    _register_approved_delete_paths([i.path for i in items])
    total_mb = round(sum(i.size_mb for i in items), 1)
    return LargeFilesResponse(
        drive=str(root),
        min_size_mb=min_size_mb,
        scanned_files=scanned,
        total_mb=total_mb,
        total_matching_count=total_matching_count,
        total_matching_mb=total_matching_mb,
        items=items,
    )


def _partial_hash(path: Path, chunk_size: int = 16384) -> Optional[str]:
    try:
        sz = path.stat().st_size
        h = hashlib.sha256()
        with open(path, "rb") as f:
            h.update(f.read(chunk_size))
            if sz > chunk_size * 2:
                f.seek(-chunk_size, os.SEEK_END)
                h.update(f.read(chunk_size))
        return h.hexdigest()
    except (PermissionError, OSError):
        return None


def _full_hash(path: Path) -> Optional[str]:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            while True:
                buf = f.read(1024 * 1024)
                if not buf:
                    break
                h.update(buf)
        return h.hexdigest()
    except (PermissionError, OSError):
        return None


def scan_duplicate_files(root_path: Optional[str] = None, min_size_mb: float = 1.0) -> DuplicatesResponse:
    roots = [Path(root_path)] if root_path else [
        Path.home() / "Downloads",
        Path.home() / "Documents",
        Path.home() / "Desktop",
        Path.home() / "Pictures",
    ]
    min_bytes = int(min_size_mb * (1024 ** 2))
    by_size: dict[int, list[Path]] = {}
    scanned = 0

    for root in roots:
        if not root.exists():
            continue
        stack = [root]
        while stack and scanned < 60000:
            cur = stack.pop()
            if _is_protected_path(cur):
                continue
            try:
                with os.scandir(cur) as it:
                    for entry in it:
                        if scanned >= 60000:
                            break
                        try:
                            if entry.is_symlink():
                                continue
                            if entry.is_file(follow_symlinks=False):
                                scanned += 1
                                sz = entry.stat(follow_symlinks=False).st_size
                                if sz >= min_bytes:
                                    by_size.setdefault(sz, []).append(Path(entry.path))
                            elif entry.is_dir(follow_symlinks=False):
                                if entry.name.lower() not in {"node_modules", ".git", "__pycache__"}:
                                    stack.append(Path(entry.path))
                        except (PermissionError, OSError):
                            continue
            except (PermissionError, OSError):
                continue

    groups: list[DuplicateGroup] = []
    for sz, paths in by_size.items():
        if len(paths) < 2:
            continue
        by_partial: dict[str, list[Path]] = {}
        for p in paths:
            ph = _partial_hash(p)
            if ph:
                by_partial.setdefault(ph, []).append(p)
        for _, p_list in by_partial.items():
            if len(p_list) < 2:
                continue
            by_full: dict[str, list[Path]] = {}
            for p in p_list:
                fh = _full_hash(p)
                if fh:
                    by_full.setdefault(fh, []).append(p)
            for fh, f_list in by_full.items():
                if len(f_list) < 2:
                    continue
                size_mb = round(sz / (1024 ** 2), 2)
                wasted_mb = round(size_mb * (len(f_list) - 1), 2)

                # Rank copies so the cleanest non-Downloads copy is suggested to keep
                def _keep_rank(fp: Path) -> tuple[int, int, int, str]:
                    name_l = fp.name.lower()
                    dir_l = str(fp.parent).lower()
                    in_downloads = 1 if "\\downloads" in dir_l else 0
                    looks_copy = 1 if (" - copy" in name_l or " (1)" in name_l or " (2)" in name_l or "copy of " in name_l) else 0
                    return (in_downloads, looks_copy, len(fp.name), str(fp))

                ranked = sorted(f_list, key=_keep_rank)
                file_items = []
                for idx, fp in enumerate(ranked):
                    try:
                        mod = datetime.fromtimestamp(fp.stat().st_mtime, tz=timezone.utc).isoformat()
                    except OSError:
                        mod = ""
                    file_items.append(
                        DuplicateFileItem(
                            path=str(fp),
                            name=fp.name,
                            directory=str(fp.parent),
                            modified_at=mod,
                            suggested_keep=(idx == 0),
                        )
                    )
                groups.append(
                    DuplicateGroup(
                        hash_id=fh[:12],
                        size_mb=size_mb,
                        wasted_mb=wasted_mb,
                        count=len(file_items),
                        files=file_items,
                    )
                )

    groups.sort(key=lambda g: g.wasted_mb, reverse=True)
    groups = groups[:50]
    _register_approved_delete_paths([f.path for g in groups for f in g.files])
    return DuplicatesResponse(
        root_path=str(root_path or "User Folders (Downloads, Documents, Desktop, Pictures)"),
        scanned_files=scanned,
        total_wasted_mb=round(sum(g.wasted_mb for g in groups), 2),
        groups=groups,
    )


def delete_files_safe(paths: list[str], use_recycle_bin: bool = True) -> ExecutionResult:
    if not paths:
        return ExecutionResult(ok=False, status="failed", action_id="delete_files", message="No files selected.")

    deleted = 0
    freed_bytes = 0
    skipped: list[str] = []

    for raw in paths:
        p = Path(raw)
        try:
            norm = str(p.resolve()).lower()
        except OSError:
            skipped.append(raw)
            continue

        if not p.exists() or not (p.is_file() or p.is_dir()):
            skipped.append(raw)
            continue
        if _is_protected_path(p) or not _is_permitted_user_path(p):
            skipped.append(f"{p.name} (protected path)")
            continue
        with _APPROVED_DELETE_LOCK:
            is_approved = norm in _APPROVED_DELETE_PATHS
        if not is_approved:
            skipped.append(f"{p.name} (not in approved scan results)")
            continue

        try:
            if p.is_file():
                sz = p.stat().st_size
            else:
                sz = sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
            if use_recycle_bin:
                ok = _send_to_recycle_bin(str(p))
            elif p.is_file():
                p.unlink()
                ok = True
            else:
                import shutil
                shutil.rmtree(p, ignore_errors=False)
                ok = True
            if ok:
                deleted += 1
                freed_bytes += sz
            else:
                skipped.append(p.name)
        except Exception:
            skipped.append(p.name)

    freed_mb = round(freed_bytes / (1024 ** 2), 2)
    mode_label = "moved to Recycle Bin" if use_recycle_bin else "permanently deleted"
    rb_id = record_rollback(
        action_type="delete_files",
        target=f"{deleted} files",
        previous_state={"paths": paths},
        new_state={"deleted": deleted, "freed_mb": freed_mb, "recycle_bin": use_recycle_bin},
        summary=f"{deleted} file(s) {mode_label} ({freed_mb} MB freed).",
    )
    msg = f"{deleted} file(s) {mode_label}, freeing {freed_mb:.1f} MB."
    if skipped:
        msg += f" Skipped {len(skipped)}."
    return ExecutionResult(
        ok=deleted > 0,
        action_id="delete_files",
        message=msg,
        reclaimed_disk_mb=freed_mb,
        rollback_id=rb_id,
        details={"deleted": deleted, "skipped": skipped},
    )


# --- 3. Privacy Cleanup ---

def _stat_paths(paths: list[Path]) -> tuple[float, int]:
    total = 0
    count = 0
    for p in paths:
        if not p.exists():
            continue
        if p.is_file():
            try:
                total += p.stat().st_size
                count += 1
            except OSError:
                pass
        elif p.is_dir():
            stack = [p]
            while stack and count < 6000:
                cur = stack.pop()
                try:
                    with os.scandir(cur) as it:
                        for e in it:
                            if count >= 6000:
                                break
                            try:
                                if e.is_file(follow_symlinks=False):
                                    total += e.stat(follow_symlinks=False).st_size
                                    count += 1
                                elif e.is_dir(follow_symlinks=False):
                                    stack.append(Path(e.path))
                            except OSError:
                                pass
                except OSError:
                    pass
    return round(total / (1024 ** 2), 2), count


def scan_privacy_targets() -> PrivacyScanResponse:
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    roaming = Path(os.environ.get("APPDATA", ""))

    specs: list[tuple[str, str, str, str, list[Path], str, Optional[str]]] = [
        (
            "windows_recent",
            "Windows Activity",
            "Recent File & Jump List History",
            "Clears Windows Quick Access recent file shortcuts and Jump List MRU entries.",
            [roaming / "Microsoft" / "Windows" / "Recent"],
            "Safe: only removes recent-opened shortcuts, never your actual files.",
            None,
        ),
        (
            "thumb_cache",
            "Windows Activity",
            "Explorer Thumbnail Cache",
            "Removes cached image/video thumbnail databases generated by File Explorer.",
            list((local / "Microsoft" / "Windows" / "Explorer").glob("thumbcache_*.db"))
            if (local / "Microsoft" / "Windows" / "Explorer").exists()
            else [],
            "Safe: Windows rebuilds thumbnails automatically when needed.",
            None,
        ),
        (
            "crash_dumps",
            "Diagnostics",
            "Local App Crash Dumps",
            "Deletes local .dmp crash snapshots stored by Windows Error Reporting.",
            [local / "CrashDumps"],
            "Safe: frees space from old app crash reports.",
            None,
        ),
        (
            "chrome_history",
            "Browser Privacy",
            "Chrome Browsing History & Cache",
            "Removes Chrome history database and media cache while preserving saved passwords & bookmarks.",
            [
                local / "Google" / "Chrome" / "User Data" / "Default" / "History",
                local / "Google" / "Chrome" / "User Data" / "Default" / "Cache",
            ],
            "Close Chrome before cleaning for complete removal.",
            "chrome.exe",
        ),
        (
            "edge_history",
            "Browser Privacy",
            "Edge Browsing History & Cache",
            "Removes Microsoft Edge history database and cache while preserving passwords & favorites.",
            [
                local / "Microsoft" / "Edge" / "User Data" / "Default" / "History",
                local / "Microsoft" / "Edge" / "User Data" / "Default" / "Cache",
            ],
            "Close Edge before cleaning for complete removal.",
            "msedge.exe",
        ),
    ]

    targets: list[PrivacyTarget] = []
    for tid, cat, name, desc, plist, note, app_close in specs:
        sz, cnt = _stat_paths(plist)
        targets.append(
            PrivacyTarget(
                id=tid,
                category=cat,
                name=name,
                description=desc,
                paths=[str(x) for x in plist],
                size_mb=sz,
                item_count=cnt,
                safe_note=note,
                requires_app_close=app_close,
            )
        )

    return PrivacyScanResponse(
        scanned_at=datetime.now(timezone.utc).isoformat(),
        total_mb=round(sum(t.size_mb for t in targets), 2),
        targets=targets,
    )


def _is_process_running(exe_name: str) -> bool:
    target = exe_name.lower()
    for p in psutil.process_iter(["name"]):
        try:
            if (p.info["name"] or "").lower() == target:
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return False


def clean_privacy_targets(target_ids: list[str]) -> ExecutionResult:
    scan = scan_privacy_targets()
    selected = [t for t in scan.targets if t.id in set(target_ids)]
    if not selected:
        return ExecutionResult(ok=False, status="failed", action_id="clean_privacy", message="No valid privacy targets selected.")

    freed = 0.0
    removed = 0
    skipped_open: list[str] = []
    for t in selected:
        if t.requires_app_close and _is_process_running(t.requires_app_close):
            skipped_open.append(f"{t.name} ({t.requires_app_close} is still open)")
            continue
        for p_str in t.paths:
            p = Path(p_str)
            if not p.exists() or _is_protected_path(p):
                continue
            if p.is_file():
                try:
                    sz = p.stat().st_size
                    p.unlink(missing_ok=True)
                    freed += sz / (1024 ** 2)
                    removed += 1
                except OSError:
                    pass
            elif p.is_dir():
                for root_dir, _, files in os.walk(p):
                    for fn in files:
                        fp = Path(root_dir) / fn
                        try:
                            sz = fp.stat().st_size
                            fp.unlink(missing_ok=True)
                            freed += sz / (1024 ** 2)
                            removed += 1
                        except OSError:
                            pass

    freed = round(freed, 2)
    if skipped_open and removed == 0:
        return ExecutionResult(
            ok=False,
            status="failed",
            action_id="clean_privacy",
            message="Close running browsers first: " + "; ".join(skipped_open),
        )

    rb_id = record_rollback(
        action_type="clean_privacy",
        target=", ".join(t.id for t in selected),
        previous_state={"target_ids": target_ids},
        new_state={"freed_mb": freed, "removed_items": removed},
        summary=f"Cleaned {len(selected) - len(skipped_open)} privacy target(s) ({removed} items, {freed:.1f} MB freed).",
    )
    msg = f"Cleaned {removed} privacy items, freeing {freed:.1f} MB."
    if skipped_open:
        msg += " Skipped open apps: " + "; ".join(skipped_open)
    return ExecutionResult(
        ok=True,
        status="partial" if skipped_open else "applied",
        action_id="clean_privacy",
        message=msg,
        reclaimed_disk_mb=freed,
        rollback_id=rb_id,
    )


# --- 4. System Optimization Toggles (MangoDisk-Inspired Categorized Registry & OS Switches) ---

def _reg_read_dword(hive: int, subkey: str, name: str, default: int) -> int:
    try:
        with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, name)
            return int(val)
    except OSError:
        return default


def _reg_write_dword(hive: int, subkey: str, name: str, value: int) -> None:
    with winreg.CreateKey(hive, subkey) as k:
        winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, int(value))


OPTIMIZATION_SPECS: list[dict[str, Any]] = [
    {
        "id": "dark_mode_apps",
        "category": "appearance",
        "title": "Use dark mode for apps",
        "description": "Applies dark theme to supported Windows applications.",
        "impact_note": "Takes effect immediately for current user; fully reversible.",
        "hive": winreg.HKEY_CURRENT_USER,
        "key": r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        "value": "AppsUseLightTheme",
        "on_val": 0,
        "off_val": 1,
        "default": 1,
        "recommended": True,
        "requires_admin": False,
        "requires_restart": False,
        "affects_all_users": False,
    },
    {
        "id": "dark_mode_system",
        "category": "appearance",
        "title": "Use dark mode for Windows",
        "description": "Applies dark theme to the Windows taskbar, Start menu, and shell.",
        "impact_note": "Takes effect immediately for current user; fully reversible.",
        "hive": winreg.HKEY_CURRENT_USER,
        "key": r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        "value": "SystemUseLightTheme",
        "on_val": 0,
        "off_val": 1,
        "default": 1,
        "recommended": True,
        "requires_admin": False,
        "requires_restart": False,
        "affects_all_users": False,
    },
    {
        "id": "show_clock_seconds",
        "category": "appearance",
        "title": "Show seconds in the taskbar clock",
        "description": "Displays live seconds in the Windows 11/10 system tray clock.",
        "impact_note": "Current user only; slightly higher tray refresh rate.",
        "hive": winreg.HKEY_CURRENT_USER,
        "key": r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced",
        "value": "ShowSecondsInSystemClock",
        "on_val": 1,
        "off_val": 0,
        "default": 0,
        "recommended": False,
        "requires_admin": False,
        "requires_restart": False,
        "affects_all_users": False,
    },
    {
        "id": "hide_task_view",
        "category": "appearance",
        "title": "Hide the Task View button",
        "description": "Removes the Task View button from the Windows taskbar.",
        "impact_note": "Current user only; takes effect immediately.",
        "hive": winreg.HKEY_CURRENT_USER,
        "key": r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced",
        "value": "ShowTaskViewButton",
        "on_val": 0,
        "off_val": 1,
        "default": 1,
        "recommended": True,
        "requires_admin": False,
        "requires_restart": False,
        "affects_all_users": False,
    },
    {
        "id": "align_taskbar_left",
        "category": "appearance",
        "title": "Align taskbar icons left",
        "description": "Moves Start and pinned taskbar icons to the classic left edge on Windows 11.",
        "impact_note": "Current user only; takes effect immediately.",
        "hive": winreg.HKEY_CURRENT_USER,
        "key": r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced",
        "value": "TaskbarAl",
        "on_val": 0,
        "off_val": 1,
        "default": 1,
        "recommended": False,
        "requires_admin": False,
        "requires_restart": False,
        "affects_all_users": False,
    },
    {
        "id": "compact_file_spacing",
        "category": "productivity",
        "title": "Use compact file spacing",
        "description": "Fits more files and folders in File Explorer windows by tightening row padding.",
        "impact_note": "Current user only; applies to new Explorer windows.",
        "hive": winreg.HKEY_CURRENT_USER,
        "key": r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced",
        "value": "UseCompactMode",
        "on_val": 1,
        "off_val": 0,
        "default": 0,
        "recommended": True,
        "requires_admin": False,
        "requires_restart": False,
        "affects_all_users": False,
    },
    {
        "id": "show_file_extensions",
        "category": "productivity",
        "title": "Always show file extensions",
        "description": "Reveals .exe, .ps1, .zip, and document extensions in File Explorer for security.",
        "impact_note": "Current user only; helps spot disguised executables.",
        "hive": winreg.HKEY_CURRENT_USER,
        "key": r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced",
        "value": "HideFileExt",
        "on_val": 0,
        "off_val": 1,
        "default": 1,
        "recommended": True,
        "requires_admin": False,
        "requires_restart": False,
        "affects_all_users": False,
    },
    {
        "id": "enable_game_mode",
        "category": "gaming",
        "title": "Enable Windows Game Mode",
        "description": "Prioritizes foreground game threads and suppresses background Windows Update restarts.",
        "impact_note": "Current user only; takes effect immediately.",
        "hive": winreg.HKEY_CURRENT_USER,
        "key": r"Software\Microsoft\GameBar",
        "value": "AutoGameModeEnabled",
        "on_val": 1,
        "off_val": 0,
        "default": 1,
        "recommended": True,
        "requires_admin": False,
        "requires_restart": False,
        "affects_all_users": False,
    },
    {
        "id": "disable_game_dvr",
        "category": "gaming",
        "title": "Disable background Game DVR capture",
        "description": "Stops Xbox Game Bar from continuously recording background video buffers.",
        "impact_note": "Reduces GPU/VRAM overhead during gaming; reversible anytime.",
        "hive": winreg.HKEY_CURRENT_USER,
        "key": r"System\GameConfigStore",
        "value": "GameDVR_Enabled",
        "on_val": 0,
        "off_val": 1,
        "default": 1,
        "recommended": True,
        "requires_admin": False,
        "requires_restart": False,
        "affects_all_users": False,
    },
    {
        "id": "disable_mouse_accel",
        "category": "gaming",
        "title": "Disable mouse acceleration",
        "description": "Turns off Windows Enhance Pointer Precision for 1:1 raw cursor movement.",
        "impact_note": "Current user only; takes effect after sign-out or Explorer restart.",
        "hive": winreg.HKEY_CURRENT_USER,
        "key": r"Control Panel\Mouse",
        "value": "MouseSpeed",
        "on_val": 0,
        "off_val": 1,
        "default": 1,
        "recommended": True,
        "requires_admin": False,
        "requires_restart": False,
        "affects_all_users": False,
        "is_string": True,
    },
    {
        "id": "disable_advertising_id",
        "category": "privacy",
        "title": "Disable Windows Advertising ID",
        "description": "Prevents apps from using your Windows advertising identifier for personalized ads.",
        "impact_note": "Current user only; zero impact on apps or games.",
        "hive": winreg.HKEY_CURRENT_USER,
        "key": r"Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo",
        "value": "Enabled",
        "on_val": 0,
        "off_val": 1,
        "default": 1,
        "recommended": True,
        "requires_admin": False,
        "requires_restart": False,
        "affects_all_users": False,
    },
    {
        "id": "disable_tailored_experiences",
        "category": "privacy",
        "title": "Disable tailored diagnostic tips",
        "description": "Stops Microsoft from using diagnostic data for personalized tips and recommendations.",
        "impact_note": "Current user only; reversible anytime.",
        "hive": winreg.HKEY_CURRENT_USER,
        "key": r"Software\Microsoft\Windows\CurrentVersion\Privacy",
        "value": "TailoredExperiencesWithDiagnosticDataEnabled",
        "on_val": 0,
        "off_val": 1,
        "default": 1,
        "recommended": True,
        "requires_admin": False,
        "requires_restart": False,
        "affects_all_users": False,
    },
    {
        "id": "hide_search_highlights",
        "category": "privacy",
        "title": "Hide taskbar Search Highlights",
        "description": "Removes dynamic Bing/trending doodles from the Windows taskbar search box.",
        "impact_note": "Current user only; cleaner taskbar with less network chatter.",
        "hive": winreg.HKEY_CURRENT_USER,
        "key": r"Software\Microsoft\Windows\CurrentVersion\SearchSettings",
        "value": "IsDynamicSearchBoxEnabled",
        "on_val": 0,
        "off_val": 1,
        "default": 1,
        "recommended": True,
        "requires_admin": False,
        "requires_restart": False,
        "affects_all_users": False,
    },
    {
        "id": "enable_storage_sense",
        "category": "storage",
        "title": "Enable Windows Storage Sense",
        "description": "Lets Windows automatically clean temporary files and Recycle Bin items when space is low.",
        "impact_note": "Current user only; runs passively in background.",
        "hive": winreg.HKEY_CURRENT_USER,
        "key": r"Software\Microsoft\Windows\CurrentVersion\StorageSense\Parameters\StoragePolicy",
        "value": "01",
        "on_val": 1,
        "off_val": 0,
        "default": 0,
        "recommended": True,
        "requires_admin": False,
        "requires_restart": False,
        "affects_all_users": False,
    },
    {
        "id": "disable_bg_apps",
        "category": "performance",
        "title": "Reduce background UWP app wakeups",
        "description": "Prevents Store/UWP apps from running silently in the background when closed.",
        "impact_note": "Current user only; saves RAM and battery without breaking desktop apps.",
        "hive": winreg.HKEY_CURRENT_USER,
        "key": r"Software\Microsoft\Windows\CurrentVersion\BackgroundAccessApplications",
        "value": "GlobalUserDisabled",
        "on_val": 1,
        "off_val": 0,
        "default": 0,
        "recommended": True,
        "requires_admin": False,
        "requires_restart": False,
        "affects_all_users": False,
    },
    {
        "id": "menu_show_delay_fast",
        "category": "performance",
        "title": "Snappy context menu animations",
        "description": "Reduces Explorer menu hover delay from 400ms to 80ms for faster UI response.",
        "impact_note": "Current user only; takes effect on next sign-in.",
        "hive": winreg.HKEY_CURRENT_USER,
        "key": r"Control Panel\Desktop",
        "value": "MenuShowDelay",
        "on_val": 80,
        "off_val": 400,
        "default": 400,
        "recommended": True,
        "requires_admin": False,
        "requires_restart": False,
        "requires_signout": True,
        "affects_all_users": False,
        "is_string": True,
    },
]


def _read_spec_enabled(spec: dict[str, Any]) -> bool:
    if spec.get("is_string"):
        try:
            with winreg.OpenKey(spec["hive"], spec["key"], 0, winreg.KEY_READ) as k:
                val, _ = winreg.QueryValueEx(k, spec["value"])
                return str(val) == str(spec["on_val"])
        except OSError:
            return spec["default"] == spec["on_val"]
    cur = _reg_read_dword(spec["hive"], spec["key"], spec["value"], spec["default"])
    return cur == spec["on_val"]


def get_optimization_toggles() -> list[OptimizationToggle]:
    toggles: list[OptimizationToggle] = []
    for s in OPTIMIZATION_SPECS:
        toggles.append(
            OptimizationToggle(
                id=s["id"],
                category=s["category"],
                title=s["title"],
                description=s["description"],
                impact_note=s["impact_note"],
                current_enabled=_read_spec_enabled(s),
                recommended_enabled=s["recommended"],
                requires_admin=s["requires_admin"],
                requires_restart=s["requires_restart"],
                requires_signout=bool(s.get("requires_signout", False)),
                affects_all_users=s["affects_all_users"],
                reversible=True,
                risk_level="low",
            )
        )
    return toggles


def apply_optimization_toggles(changes: dict[str, bool]) -> tuple[ExecutionResult, list[VisibleDiffItem]]:
    spec_map = {s["id"]: s for s in OPTIMIZATION_SPECS}
    applied: list[str] = []
    prev_states: dict[str, bool] = {}
    diffs: list[VisibleDiffItem] = []

    for tid, target_enabled in changes.items():
        spec = spec_map.get(tid)
        if not spec:
            continue
        before = _read_spec_enabled(spec)
        prev_states[tid] = before
        val = spec["on_val"] if target_enabled else spec["off_val"]
        try:
            with winreg.CreateKey(spec["hive"], spec["key"]) as k:
                if spec.get("is_string"):
                    winreg.SetValueEx(k, spec["value"], 0, winreg.REG_SZ, str(val))
                else:
                    winreg.SetValueEx(k, spec["value"], 0, winreg.REG_DWORD, int(val))
            applied.append(spec["title"])
            diffs.append(
                VisibleDiffItem(
                    metric=spec["title"],
                    before="Enabled" if before else "Disabled",
                    after="Enabled" if target_enabled else "Disabled",
                    delta="Updated",
                    improved=True,
                    navigate_to="optimization",
                )
            )
        except OSError:
            continue

    if not applied:
        return (
            ExecutionResult(ok=False, action_id="apply_optimizations", message="No optimization changes applied."),
            [],
        )

    rb_id = record_rollback(
        action_type="apply_optimizations",
        target=f"{len(applied)} Windows settings",
        previous_state={"changes": prev_states},
        new_state={"changes": changes},
        summary=f"Applied {len(applied)} system optimization toggle(s).",
    )
    return (
        ExecutionResult(
            ok=True,
            action_id="apply_optimizations",
            message=f"Applied {len(applied)} system optimization setting(s) cleanly.",
            rollback_id=rb_id,
            details={"applied": applied},
        ),
        diffs,
    )


# --- 5. Startup Items Toggle & Installed Apps Uninstaller ---

def toggle_startup_item(name: str, location: str, enable: bool) -> ExecutionResult:
    """Delegates to the shared location-aware startup service."""
    return toggle_startup_entry(name=name, location=location, enable=enable)


def list_installed_apps() -> list[InstalledAppItem]:
    apps: list[InstalledAppItem] = []
    seen_names: set[str] = set()
    roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive, subkey in roots:
        try:
            with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ) as root_k:
                i = 0
                while True:
                    try:
                        key_name = winreg.EnumKey(root_k, i)
                        i += 1
                    except OSError:
                        break
                    try:
                        with winreg.OpenKey(root_k, key_name, 0, winreg.KEY_READ) as app_k:
                            name, _ = winreg.QueryValueEx(app_k, "DisplayName")
                            name_str = str(name).strip()
                            if not name_str or name_str.lower() in seen_names:
                                continue
                            try:
                                sys_comp, _ = winreg.QueryValueEx(app_k, "SystemComponent")
                                if int(sys_comp) == 1:
                                    continue
                            except OSError:
                                pass
                            try:
                                uninst, _ = winreg.QueryValueEx(app_k, "UninstallString")
                                uninst_str = str(uninst).strip()
                            except OSError:
                                continue
                            if not uninst_str:
                                continue
                            seen_names.add(name_str.lower())
                            pub = ""
                            ver = ""
                            dt = ""
                            sz_mb = 0.0
                            try:
                                pub = str(winreg.QueryValueEx(app_k, "Publisher")[0])
                            except OSError:
                                pass
                            try:
                                ver = str(winreg.QueryValueEx(app_k, "DisplayVersion")[0])
                            except OSError:
                                pass
                            try:
                                dt = str(winreg.QueryValueEx(app_k, "InstallDate")[0])
                            except OSError:
                                pass
                            try:
                                kb = int(winreg.QueryValueEx(app_k, "EstimatedSize")[0])
                                sz_mb = round(kb / 1024.0, 1)
                            except OSError:
                                pass
                            apps.append(
                                InstalledAppItem(
                                    id=key_name,
                                    name=name_str,
                                    publisher=pub,
                                    version=ver,
                                    size_mb=sz_mb,
                                    install_date=dt,
                                    uninstall_string=uninst_str,
                                )
                            )
                    except OSError:
                        continue
        except OSError:
            continue

    apps.sort(key=lambda a: (a.size_mb, a.name.lower()), reverse=True)
    return apps


def launch_app_uninstaller(app_id: str) -> ExecutionResult:
    apps = list_installed_apps()
    target = next((a for a in apps if a.id == app_id), None)
    if not target:
        return ExecutionResult(ok=False, action_id="uninstall_app", message="Application not found.")
    try:
        subprocess.Popen(target.uninstall_string, shell=True)
        return ExecutionResult(
            ok=True,
            action_id="uninstall_app",
            message=f"Launched official uninstaller for {target.name}.",
        )
    except Exception as exc:
        return ExecutionResult(ok=False, action_id="uninstall_app", message=f"Failed to launch uninstaller: {exc}")


# --- 6. Unified Operation History ---

UNDOABLE_ACTION_TYPES = frozenset(
    {
        "power_plan",
        "set_power_plan",
        "eco_qos",
        "enable_eco_qos",
        "apply_optimizations",
        "startup_item",
        "toggle_startup",
        "toggle_fast_startup",
        "game_mode",
        "enable_game_mode",
        "activate_profile",
    }
)


def scan_dev_storage(custom_roots: Optional[list[str]] = None) -> DevStorageResponse:
    """Finds stale node_modules, __pycache__, .venv, target/, .gradle, and large local AI model blobs."""
    candidates: list[Path] = []
    if custom_roots:
        candidates = [Path(r) for r in custom_roots if Path(r).exists()]
    else:
        for cand in [
            Path.home() / "projects",
            Path(r"C:\projects"),
            Path.home() / "Desktop",
            Path.home() / "Documents",
            Path.home() / ".cache" / "huggingface",
            Path.home() / ".ollama" / "models",
        ]:
            if cand.exists():
                candidates.append(cand)

    items: list[DevStorageItem] = []
    seen: set[str] = set()
    now_ts = time.time()
    build_dir_names = {
        "node_modules": ("Node Dependencies", True, "Rebuildable anytime via npm/pnpm/yarn install."),
        "__pycache__": ("Python Bytecode", True, "Rebuildable Python bytecode cache."),
        "target": ("Rust/Maven Build", True, "Rebuildable compiler build output."),
        ".gradle": ("Gradle Cache", True, "Rebuildable Android/Java build cache."),
        "dist": ("Frontend Build Dist", True, "Rebuildable static output folder."),
    }

    for root in candidates:
        stack: list[tuple[Path, int]] = [(root, 0)]
        while stack and len(items) < 80:
            cur, depth = stack.pop()
            if depth > 4 or _is_protected_path(cur):
                continue
            try:
                with os.scandir(cur) as it:
                    for entry in it:
                        try:
                            if entry.is_symlink():
                                continue
                            lname = entry.name.lower()
                            ep = Path(entry.path)
                            key = str(ep).lower()
                            if entry.is_dir(follow_symlinks=False):
                                if lname in build_dir_names and key not in seen:
                                    seen.add(key)
                                    st_dir = entry.stat(follow_symlinks=False)
                                    age_days = max(0, int((now_ts - st_dir.st_mtime) / 86400))
                                    # Only flag larger/older build artifacts to avoid noise
                                    sz_bytes, _ = _fast_dir_size(ep, {"cancel": False, "files_checked": 0, "bytes_scanned": 0, "current_item": ""})
                                    sz_mb = round(sz_bytes / (1024 ** 2), 1)
                                    if sz_mb >= 20.0:
                                        kind, safe_clean, note = build_dir_names[lname]
                                        items.append(
                                            DevStorageItem(
                                                id=f"dev_{len(items)}",
                                                kind=kind,
                                                name=f"{ep.parent.name}\\{entry.name}",
                                                path=str(ep),
                                                size_mb=sz_mb,
                                                age_days=age_days,
                                                safe_to_clean=safe_clean and age_days >= 14,
                                                note=f"{note} Last modified {age_days}d ago.",
                                            )
                                        )
                                elif lname not in {".git", "windows", "program files"}:
                                    stack.append((ep, depth + 1))
                            elif entry.is_file(follow_symlinks=False):
                                ext = ep.suffix.lower()
                                if ext in {".gguf", ".safetensors", ".pt", ".pth", ".onnx"} and key not in seen:
                                    st_f = entry.stat(follow_symlinks=False)
                                    sz_mb = round(st_f.st_size / (1024 ** 2), 1)
                                    if sz_mb >= 100.0:
                                        seen.add(key)
                                        age_days = max(0, int((now_ts - st_f.st_mtime) / 86400))
                                        items.append(
                                            DevStorageItem(
                                                id=f"dev_{len(items)}",
                                                kind="AI Model / Checkpoint",
                                                name=ep.name,
                                                path=str(ep),
                                                size_mb=sz_mb,
                                                age_days=age_days,
                                                safe_to_clean=False,
                                                note="Local ML model weight file — review before removing.",
                                            )
                                        )
                        except (PermissionError, OSError):
                            continue
            except (PermissionError, OSError):
                continue

    items.sort(key=lambda x: x.size_mb, reverse=True)
    _register_approved_delete_paths([i.path for i in items])
    return DevStorageResponse(
        scanned_roots=[str(c) for c in candidates],
        total_mb=round(sum(i.size_mb for i in items), 1),
        items=items,
    )


def get_operation_history(limit: int = 50) -> list[OperationHistoryItem]:
    items: list[OperationHistoryItem] = []
    for rb in list_rollbacks(limit=limit):
        undone = bool(rb["undone"])
        items.append(
            OperationHistoryItem(
                id=f"rb_{rb['id']}",
                created_at=rb["created_at"],
                source="action",
                action_type=rb["action_type"],
                target=rb["target"],
                summary=rb["summary"],
                can_undo=(not undone) and (rb["action_type"] in UNDOABLE_ACTION_TYPES),
                undone=undone,
                rollback_id=rb["id"],
            )
        )
    for cmd in list_command_history(limit=limit):
        items.append(
            OperationHistoryItem(
                id=f"cmd_{cmd['id']}",
                created_at=cmd["created_at"],
                source="command",
                action_type=f"{cmd['input_type']}:{cmd['intent']}",
                target=cmd["raw_query"],
                summary=cmd["response_summary"],
                can_undo=False,
                undone=False,
            )
        )
    items.sort(key=lambda x: x.created_at, reverse=True)
    return items[:limit]
