"""承認処理。二重実行はSQLiteの条件付きUPDATEの更新件数で判定する(session_stateには頼らない)。"""
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from src import alert, pdf_report
from src.db import TS_FMT, connect, now_str

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ApprovalResult:
    # conflict | completed_no_notify | completed_notified | error
    outcome: str
    pdf_path: Path | None = None


def update_exception_status(
    record_id: int,
    detail: str,
    needs_notify: bool,
    approver: str,
    db_path: Path | None = None,
) -> bool:
    """pending/error のときだけ更新する。通知要→processing、通知不要→completed(I5)。

    影響行数が1のときだけ True。既に processing/completed のレコードには何も起きない。
    """
    approver = (approver or "").strip()
    if not approver:
        raise ValueError("approver_required")
    now = now_str()
    new_status = "processing" if needs_notify else "completed"
    conn = connect(db_path)
    try:
        cur = conn.execute(
            "UPDATE exceptions SET detail_memo = ?, notification_required = ?, "
            "process_status = ?, approved_by = ?, approved_at = ?, updated_at = ? "
            "WHERE id = ? AND process_status IN ('pending', 'error')",
            (detail, 1 if needs_notify else 0, new_status, approver, now, now, record_id),
        )
        return cur.rowcount == 1
    finally:
        conn.close()


def _finish_processing(record_id: int, new_status: str, db_path: Path | None) -> bool:
    conn = connect(db_path)
    try:
        cur = conn.execute(
            "UPDATE exceptions SET process_status = ?, updated_at = ? "
            "WHERE id = ? AND process_status = 'processing'",
            (new_status, now_str(), record_id),
        )
        return cur.rowcount == 1
    finally:
        conn.close()


def approve_exception(
    record_id: int,
    detail: str,
    needs_notify: bool,
    approver: str,
    db_path: Path | None = None,
    output_dir: Path | None = None,
) -> ApprovalResult:
    """画面の承認ボタンから呼ぶ入口。ロック取得に成功したときだけPDF生成へ進む。"""
    if not update_exception_status(record_id, detail, needs_notify, approver, db_path):
        return ApprovalResult("conflict")
    if not needs_notify:
        return ApprovalResult("completed_no_notify")

    try:
        path = pdf_report.generate_notification_pdf(record_id, db_path, output_dir)
    except Exception as e:  # noqa: BLE001 - 本文は記録・送信しない(型名のみ)
        logger.error("PDF生成に失敗 record_id=%s (%s)", record_id, type(e).__name__)
        _finish_processing(record_id, "error", db_path)
        alert.send_safe_discord_alert("pdf_generation_failed", count=1, record_id=record_id)
        return ApprovalResult("error")

    _finish_processing(record_id, "completed", db_path)
    return ApprovalResult("completed_notified", path)


def recover_stuck_processing_records(
    timeout_minutes: int = 30,
    db_path: Path | None = None,
    now: datetime | None = None,
) -> int:
    """timeout_minutes 以上 processing のままのレコードを error に戻し、件数を返す。"""
    now = now or datetime.now()
    threshold = (now - timedelta(minutes=timeout_minutes)).strftime(TS_FMT)
    conn = connect(db_path)
    try:
        cur = conn.execute(
            "UPDATE exceptions SET process_status = 'error', updated_at = ? "
            "WHERE process_status = 'processing' AND updated_at <= ?",
            (now.strftime(TS_FMT), threshold),
        )
        count = cur.rowcount
    finally:
        conn.close()
    if count:
        alert.send_safe_discord_alert("stuck_processing_recovered", count=count)
    return count
