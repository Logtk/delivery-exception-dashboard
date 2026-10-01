import threading
from datetime import datetime, timedelta

import pytest

from conftest import fetch_all
from src import approval, db, pdf_report
from src.approval import approve_exception, recover_stuck_processing_records, update_exception_status


def status_of(db_path, rid):
    return fetch_all(db_path, "SELECT * FROM exceptions WHERE id = ?", (rid,))[0]


# ---- AC-2 / I5 ----
def test_ac2_no_notify_completes_with_approver_and_time(db_path, one_record):
    assert update_exception_status(one_record, "不在のため持ち戻り", False, "事務 太郎", db_path) is True
    r = status_of(db_path, one_record)
    assert r["process_status"] == "completed"
    assert r["notification_required"] == 0 and r["detail_memo"] == "不在のため持ち戻り"
    assert r["approved_by"] == "事務 太郎" and r["approved_at"]


def test_i5_completed_record_cannot_be_resaved(db_path, one_record):
    update_exception_status(one_record, "first", False, "A", db_path)
    assert update_exception_status(one_record, "second", False, "B", db_path) is False
    r = status_of(db_path, one_record)
    assert r["detail_memo"] == "first" and r["approved_by"] == "A"


def test_blank_approver_is_rejected(db_path, one_record):
    with pytest.raises(ValueError):
        update_exception_status(one_record, "x", True, "  ", db_path)
    assert status_of(db_path, one_record)["process_status"] == "pending"


# ---- AC-3 ----
def test_ac3_notify_goes_processing_then_completed_with_pdf(db_path, dirs, one_record, monkeypatch):
    seen = {}
    real = pdf_report.generate_notification_pdf

    def spy(rid, db_path_=None, out=None):
        seen["during"] = status_of(db_path, rid)["process_status"]
        return real(rid, db_path_, out)
    monkeypatch.setattr(pdf_report, "generate_notification_pdf", spy)

    res = approve_exception(one_record, "入館拒否のため", True, "事務 太郎", db_path, dirs["output"])

    assert seen["during"] == "processing"
    assert res.outcome == "completed_notified"
    assert status_of(db_path, one_record)["process_status"] == "completed"
    assert res.pdf_path.exists() and res.pdf_path.read_bytes().startswith(b"%PDF")
    assert res.pdf_path.name == "100000000001_20261001143000.pdf"  # I2: 発生日時ベース
    assert [p.name for p in dirs["output"].iterdir()] == [res.pdf_path.name]  # .tmpが残らない


def test_ac3_pdf_failure_becomes_error_then_retry_via_processing(db_path, dirs, one_record, monkeypatch, discord):
    def boom(*a, **k):
        raise RuntimeError("SECRET-DETAIL")
    monkeypatch.setattr(pdf_report, "generate_notification_pdf", boom)

    res = approve_exception(one_record, "memo", True, "A", db_path, dirs["output"])
    assert res.outcome == "error"
    assert status_of(db_path, one_record)["process_status"] == "error"
    assert discord == [{"error_type": "pdf_generation_failed", "count": 1, "file_name": "", "record_id": one_record}]
    assert "SECRET" not in str(discord)

    monkeypatch.undo()
    during = {}
    real = pdf_report.generate_notification_pdf

    def spy(rid, db_path_=None, out=None):
        during["s"] = status_of(db_path, rid)["process_status"]
        return real(rid, db_path_, out)
    monkeypatch.setattr(pdf_report, "generate_notification_pdf", spy)
    res = approve_exception(one_record, "memo2", True, "B", db_path, dirs["output"])  # errorから再試行
    assert during["s"] == "processing"  # 再試行も processing を経由
    assert res.outcome == "completed_notified"
    assert status_of(db_path, one_record)["process_status"] == "completed"


def test_retry_overwrites_same_file(db_path, dirs, one_record):
    p1 = pdf_report.generate_notification_pdf(one_record, db_path, dirs["output"])
    p2 = pdf_report.generate_notification_pdf(one_record, db_path, dirs["output"])
    assert p1 == p2 and len(list(dirs["output"].iterdir())) == 1


def test_pdf_handles_markup_chars_and_long_japanese_memo(db_path, dirs, one_record):
    update_exception_status(one_record, "<b>&</b>\n" + "長い説明" * 200, True, "A", db_path)
    assert pdf_report.generate_notification_pdf(one_record, db_path, dirs["output"]).stat().st_size > 1000


def test_pdf_for_missing_record_raises(db_path, dirs):
    with pytest.raises(LookupError):
        pdf_report.generate_notification_pdf(9999, db_path, dirs["output"])


# ---- AC-6 ----
def test_ac6_second_approval_is_rejected(db_path, dirs, one_record, monkeypatch):
    calls = []
    real = pdf_report.generate_notification_pdf
    monkeypatch.setattr(pdf_report, "generate_notification_pdf",
                        lambda *a, **k: calls.append(1) or real(*a, **k))
    first = approve_exception(one_record, "m", True, "A", db_path, dirs["output"])
    second = approve_exception(one_record, "m2", True, "B", db_path, dirs["output"])
    assert first.outcome == "completed_notified" and second.outcome == "conflict"
    assert len(calls) == 1
    assert status_of(db_path, one_record)["approved_by"] == "A"


def test_ac6_concurrent_approvals_only_one_wins_and_one_pdf(db_path, dirs, one_record, monkeypatch):
    calls = []
    real = pdf_report.generate_notification_pdf
    monkeypatch.setattr(pdf_report, "generate_notification_pdf",
                        lambda *a, **k: calls.append(1) or real(*a, **k))
    n = 8
    barrier = threading.Barrier(n)
    outcomes = []

    def worker(i):
        barrier.wait()
        outcomes.append(approve_exception(one_record, "m", True, f"user{i}", db_path, dirs["output"]).outcome)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    [t.start() for t in threads]
    [t.join() for t in threads]

    assert outcomes.count("completed_notified") == 1 and outcomes.count("conflict") == n - 1
    assert len(calls) == 1 and len(list(dirs["output"].iterdir())) == 1


def test_ac6_conditional_update_is_the_lock_not_the_caller(db_path, one_record):
    assert update_exception_status(one_record, "m", True, "A", db_path) is True   # pending -> processing
    assert update_exception_status(one_record, "m", True, "B", db_path) is False  # processing は弾く
    assert update_exception_status(one_record, "m", False, "B", db_path) is False
    assert status_of(db_path, one_record)["approved_by"] == "A"


# ---- 復旧処理(I4) ----
def test_recover_stuck_processing_returns_to_error(db_path, one_record, discord):
    update_exception_status(one_record, "m", True, "A", db_path)  # processing のまま放置
    now = datetime.now()

    assert recover_stuck_processing_records(30, db_path, now + timedelta(minutes=10)) == 0  # まだ待つ
    assert status_of(db_path, one_record)["process_status"] == "processing"

    assert recover_stuck_processing_records(30, db_path, now + timedelta(minutes=31)) == 1
    assert status_of(db_path, one_record)["process_status"] == "error"
    assert discord == [{"error_type": "stuck_processing_recovered", "count": 1, "file_name": "", "record_id": None}]
    # errorに戻れば再試行できる
    assert update_exception_status(one_record, "m", False, "A", db_path) is True


def test_recover_does_not_touch_other_statuses(db_path, one_record):
    assert recover_stuck_processing_records(0, db_path, datetime.now() + timedelta(days=1)) == 0
    assert status_of(db_path, one_record)["process_status"] == "pending"
