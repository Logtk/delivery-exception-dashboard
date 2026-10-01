"""SQLiteスキーマと接続ヘルパー。タイムスタンプはJST想定のローカル時刻文字列(YYYY-MM-DD HH:MM:SS)で統一する。"""
import sqlite3
from datetime import datetime
from pathlib import Path

from config import load_settings

TS_FMT = "%Y-%m-%d %H:%M:%S"

SCHEMA = """
CREATE TABLE IF NOT EXISTS shipper_master (
    shipper_id            TEXT PRIMARY KEY,
    shipper_name          TEXT NOT NULL,
    destination_name      TEXT NOT NULL,
    contact_display_value TEXT NOT NULL,
    default_notify_flag   INTEGER NOT NULL CHECK (default_notify_flag IN (0, 1)),
    report_format         TEXT NOT NULL DEFAULT 'PDF_Standard'
);

CREATE TABLE IF NOT EXISTS exceptions (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    tracking_no           TEXT NOT NULL,
    shipper_id            TEXT NOT NULL REFERENCES shipper_master(shipper_id),
    consignee_name        TEXT NOT NULL,
    ht_status             TEXT NOT NULL CHECK (ht_status IN ('不在', '受取拒否', '住所不明')),
    occurrence_time       TEXT NOT NULL,
    driver_id             TEXT NOT NULL,
    detail_memo           TEXT,
    notification_required INTEGER CHECK (notification_required IN (0, 1)),
    process_status        TEXT NOT NULL DEFAULT 'pending'
        CHECK (process_status IN ('pending', 'processing', 'completed', 'error')),
    approved_by           TEXT,
    approved_at           TEXT,
    created_at            TEXT NOT NULL,
    updated_at            TEXT NOT NULL,
    UNIQUE (tracking_no, occurrence_time)
);

CREATE INDEX IF NOT EXISTS idx_exceptions_status ON exceptions(process_status);

CREATE TABLE IF NOT EXISTS imported_files (
    file_hash   TEXT PRIMARY KEY,
    file_name   TEXT NOT NULL,
    imported_at TEXT NOT NULL
);
"""


def now_str(now: datetime | None = None) -> str:
    return (now or datetime.now()).strftime(TS_FMT)


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    """autocommit(isolation_level=None)で開き、トランザクションは呼び出し側が BEGIN/COMMIT で明示する。"""
    path = Path(db_path) if db_path else load_settings().db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, isolation_level=None, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


def init_db(db_path: Path | None = None) -> None:
    conn = connect(db_path)
    try:
        conn.executescript(SCHEMA)
    finally:
        conn.close()


def seed_shipper_master(rows: list[dict], db_path: Path | None = None) -> int:
    """荷主マスタを投入する(既存IDは上書き)。"""
    conn = connect(db_path)
    try:
        conn.execute("BEGIN")
        for r in rows:
            conn.execute(
                "INSERT OR REPLACE INTO shipper_master VALUES (?, ?, ?, ?, ?, ?)",
                (
                    r["shipper_id"],
                    r["shipper_name"],
                    r["destination_name"],
                    r["contact_display_value"],
                    1 if r["default_notify_flag"] else 0,
                    r.get("report_format", "PDF_Standard"),
                ),
            )
        conn.execute("COMMIT")
    finally:
        conn.close()
    return len(rows)
