import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Optional
from .config import DB_PATH, DEFAULT_USER_WHITELIST


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS rollback_ledger (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                action_type TEXT NOT NULL,
                target TEXT NOT NULL,
                previous_state_json TEXT NOT NULL,
                new_state_json TEXT NOT NULL,
                summary TEXT NOT NULL,
                undone INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS reports (
                id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                vitality_score INTEGER NOT NULL,
                report_json TEXT NOT NULL,
                markdown TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS whitelist (
                process_name TEXT PRIMARY KEY,
                added_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS command_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                input_type TEXT NOT NULL,
                raw_query TEXT NOT NULL,
                intent TEXT NOT NULL,
                response_summary TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS benchmarks (
                id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                label TEXT NOT NULL,
                power_plan TEXT NOT NULL,
                cpu_ops_per_sec REAL NOT NULL,
                memory_bandwidth_mbps REAL NOT NULL,
                memory_latency_ns REAL NOT NULL,
                disk_write_mbps REAL NOT NULL,
                disk_read_mbps REAL NOT NULL,
                ui_responsiveness_ms REAL NOT NULL,
                composite_score INTEGER NOT NULL,
                conditions_json TEXT NOT NULL
            )
            """
        )
        existing = conn.execute("SELECT COUNT(*) FROM whitelist").fetchone()[0]
        if existing == 0:
            now = datetime.now(timezone.utc).isoformat()
            conn.executemany(
                "INSERT OR IGNORE INTO whitelist (process_name, added_at) VALUES (?, ?)",
                [(name.lower(), now) for name in DEFAULT_USER_WHITELIST],
            )
        conn.commit()


def get_whitelist() -> list[str]:
    with get_conn() as conn:
        rows = conn.execute("SELECT process_name FROM whitelist ORDER BY process_name").fetchall()
        return [r["process_name"] for r in rows]


def add_whitelist(process_name: str) -> list[str]:
    clean = process_name.strip().lower()
    if clean:
        with get_conn() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO whitelist (process_name, added_at) VALUES (?, ?)",
                (clean, datetime.now(timezone.utc).isoformat()),
            )
            conn.commit()
    return get_whitelist()


def remove_whitelist(process_name: str) -> list[str]:
    clean = process_name.strip().lower()
    with get_conn() as conn:
        conn.execute("DELETE FROM whitelist WHERE process_name = ?", (clean,))
        conn.commit()
    return get_whitelist()


def record_rollback(
    action_type: str,
    target: str,
    previous_state: dict[str, Any],
    new_state: dict[str, Any],
    summary: str,
) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO rollback_ledger
            (created_at, action_type, target, previous_state_json, new_state_json, summary, undone)
            VALUES (?, ?, ?, ?, ?, ?, 0)
            """,
            (
                datetime.now(timezone.utc).isoformat(),
                action_type,
                target,
                json.dumps(previous_state),
                json.dumps(new_state),
                summary,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def list_rollbacks(limit: int = 30) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM rollback_ledger ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]


def get_rollback(rollback_id: int) -> Optional[dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM rollback_ledger WHERE id = ?", (rollback_id,)
        ).fetchone()
        return dict(row) if row else None


def mark_rollback_undone(rollback_id: int) -> None:
    with get_conn() as conn:
        conn.execute("UPDATE rollback_ledger SET undone = 1 WHERE id = ?", (rollback_id,))
        conn.commit()


def save_report(report_id: str, created_at: str, score: int, report_json: str, markdown: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO reports (id, created_at, vitality_score, report_json, markdown) VALUES (?, ?, ?, ?, ?)",
            (report_id, created_at, score, report_json, markdown),
        )
        conn.commit()


def list_reports(limit: int = 15) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, created_at, vitality_score, report_json, markdown FROM reports ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def log_command(input_type: str, raw_query: str, intent: str, response_summary: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO command_history (created_at, input_type, raw_query, intent, response_summary) VALUES (?, ?, ?, ?, ?)",
            (datetime.now(timezone.utc).isoformat(), input_type, raw_query, intent, response_summary),
        )
        conn.commit()


def list_command_history(limit: int = 50) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM command_history ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]


def save_benchmark_run(row: dict[str, Any]) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO benchmarks
            (id, created_at, label, power_plan, cpu_ops_per_sec, memory_bandwidth_mbps,
             memory_latency_ns, disk_write_mbps, disk_read_mbps, ui_responsiveness_ms,
             composite_score, conditions_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["id"],
                row["created_at"],
                row["label"],
                row["power_plan"],
                row["cpu_ops_per_sec"],
                row["memory_bandwidth_mbps"],
                row["memory_latency_ns"],
                row["disk_write_mbps"],
                row["disk_read_mbps"],
                row["ui_responsiveness_ms"],
                row["composite_score"],
                json.dumps(row.get("conditions", {})),
            ),
        )
        conn.commit()


def list_benchmarks(limit: int = 20) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM benchmarks ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]
