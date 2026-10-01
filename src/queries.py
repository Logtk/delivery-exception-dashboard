"""画面用の読み取りクエリ。"""
from pathlib import Path

from src.db import connect


def list_exceptions(statuses: tuple[str, ...], db_path: Path | None = None) -> list[dict]:
    conn = connect(db_path)
    try:
        marks = ",".join("?" * len(statuses))
        rows = conn.execute(
            "SELECT e.*, s.shipper_name, s.default_notify_flag "
            "FROM exceptions e LEFT JOIN shipper_master s ON s.shipper_id = e.shipper_id "
            f"WHERE e.process_status IN ({marks}) ORDER BY e.occurrence_time DESC, e.id DESC",
            statuses,
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def count_by_status(status: str, db_path: Path | None = None) -> int:
    conn = connect(db_path)
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM exceptions WHERE process_status = ?", (status,)
        ).fetchone()[0]
    finally:
        conn.close()
