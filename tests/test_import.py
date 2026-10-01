import shutil
from datetime import date

from conftest import HEADER, fetch_all, row, write_csv
from generate_mock_data import generate_files
from src import alert, importer
from src.importer import poll_and_import_csv


def run(db_path, dirs):
    return poll_and_import_csv(dirs["inbox"], dirs["archive"], dirs["error"], db_path)


# ---- AC-1 ----
def test_ac1_only_csv_and_only_target_statuses(db_path, dirs, discord):
    write_csv(
        dirs["inbox"] / "ok.csv",
        row("100000000001", status="不在"),
        row("100000000002", status="受取拒否"),
        row("100000000003", status="住所不明"),
        row("100000000004", status="配達完了"),
    )
    (dirs["inbox"] / "writing.csv.tmp").write_text("garbage", encoding="utf-8")
    (dirs["inbox"] / "note.txt").write_text("x", encoding="utf-8")

    res = run(db_path, dirs)

    assert [r["tracking_no"] for r in fetch_all(db_path)] == ["100000000001", "100000000002", "100000000003"]
    assert res["rows_skipped_status"] == 1 and res["rows_skipped_invalid"] == 0
    assert (dirs["archive"] / "ok.csv").exists() and not (dirs["inbox"] / "ok.csv").exists()
    assert (dirs["inbox"] / "writing.csv.tmp").exists()  # .tmp は無視して残る
    assert (dirs["inbox"] / "note.txt").exists()
    assert discord == []  # 対象外ステータスの読み飛ばしでは通知しない


# ---- I1: 再配達 ----
def test_i1_redelivery_same_tracking_different_time_are_separate_records(db_path, dirs):
    write_csv(
        dirs["inbox"] / "r.csv",
        row("100000000001", time="2026-10-01 10:00:00"),
        row("100000000001", time="2026-10-01 14:00:00", status="受取拒否"),
    )
    res = run(db_path, dirs)
    recs = fetch_all(db_path)
    assert res["rows_inserted"] == 2
    assert len(recs) == 2 and {r["occurrence_time"] for r in recs} == {"2026-10-01 10:00:00", "2026-10-01 14:00:00"}


def test_i1_same_tracking_and_time_in_another_file_is_ignored(db_path, dirs):
    write_csv(dirs["inbox"] / "a.csv", row())
    run(db_path, dirs)
    write_csv(dirs["inbox"] / "b.csv", row(), row("100000000002"))  # 内容が違うファイル(ハッシュは別)
    res = run(db_path, dirs)
    assert res["rows_inserted"] == 1 and res["rows_duplicate"] == 1
    assert len(fetch_all(db_path)) == 2


# ---- AC-5 ----
def test_ac5_same_hash_not_imported_twice_and_no_alert(db_path, dirs, discord):
    write_csv(dirs["inbox"] / "a.csv", row())
    run(db_path, dirs)
    shutil.copy(dirs["archive"] / "a.csv", dirs["inbox"] / "a_again.csv")  # 同内容を別名で再配置

    res = run(db_path, dirs)

    assert res["files_duplicate"] == 1 and res["rows_inserted"] == 0
    assert len(fetch_all(db_path)) == 1
    assert len(fetch_all(db_path, "SELECT * FROM imported_files")) == 1
    assert not (dirs["inbox"] / "a_again.csv").exists()  # I6: inbox に残さない
    assert (dirs["archive"] / "a_again.csv").exists()
    assert discord == []


def test_ac5_wrong_header_goes_to_error_dir(db_path, dirs, discord):
    write_csv(dirs["inbox"] / "bad.csv", "x,y,z,w,v,u",
              header="slip_no,shipper_id,consignee_name,occurrence_time,ht_status,driver_id")
    res = run(db_path, dirs)
    assert res["files_error"] == 1
    assert (dirs["error"] / "bad.csv").exists() and not (dirs["inbox"] / "bad.csv").exists()
    assert fetch_all(db_path) == [] and fetch_all(db_path, "SELECT * FROM imported_files") == []
    assert discord == [{"error_type": "header_error", "count": 1, "file_name": "bad.csv", "record_id": None}]


def test_ac5_missing_values_skipped_rest_imported_and_count_notified(db_path, dirs, discord):
    write_csv(
        dirs["inbox"] / "m.csv",
        row("100000000001"),
        row("100000000002", consignee=""),          # 必須値欠け
        row("100000000003", driver=""),             # 必須値欠け
        row("100000000004", shipper="SHP-999"),     # I7: 荷主マスタに無い
        row("100000000005", time="not-a-date"),     # 日時不正
        row("100000000006", status="配達完了"),
        row("../evil", status="不在"),              # ファイル名に使えない伝票番号
    )
    res = run(db_path, dirs)
    assert [r["tracking_no"] for r in fetch_all(db_path)] == ["100000000001"]
    assert res["rows_skipped_invalid"] == 5
    assert discord == [{"error_type": "rows_skipped", "count": 5, "file_name": "m.csv", "record_id": None}]
    assert (dirs["archive"] / "m.csv").exists()


def test_empty_status_row_counts_as_missing_not_status_skip(db_path, dirs, discord):
    write_csv(dirs["inbox"] / "e.csv", row(status=""))
    res = run(db_path, dirs)
    assert res["rows_skipped_invalid"] == 1 and discord[0]["count"] == 1


def test_non_utf8_file_goes_to_error_dir(db_path, dirs, discord):
    (dirs["inbox"] / "sjis.csv").write_bytes((HEADER + "\n" + row()).encode("cp932"))
    run(db_path, dirs)
    assert (dirs["error"] / "sjis.csv").exists()
    assert discord[0]["error_type"] == "decode_error"


def test_utf8_bom_header_is_accepted(db_path, dirs):
    (dirs["inbox"] / "bom.csv").write_bytes(b"\xef\xbb\xbf" + (HEADER + "\n" + row() + "\n").encode("utf-8"))
    assert run(db_path, dirs)["rows_inserted"] == 1


# ---- I8 ----
def test_i8_commit_happens_before_move(db_path, dirs, monkeypatch):
    write_csv(dirs["inbox"] / "a.csv", row())

    def fail_move(*a, **k):
        raise OSError("locked")
    monkeypatch.setattr(importer.shutil, "move", fail_move)
    run(db_path, dirs)  # 移動に失敗しても取り込みはコミット済み
    assert len(fetch_all(db_path)) == 1 and (dirs["inbox"] / "a.csv").exists()

    monkeypatch.undo()
    res = run(db_path, dirs)  # 次回はハッシュで検知してarchiveへ移すだけ
    assert res["files_duplicate"] == 1 and len(fetch_all(db_path)) == 1
    assert (dirs["archive"] / "a.csv").exists()


def test_failure_mid_file_rolls_back_whole_file(db_path, dirs, discord, monkeypatch):
    write_csv(dirs["inbox"] / "a.csv", row("100000000001"), row("100000000002"))
    real = importer._clean_row
    n = {"i": 0}

    def flaky(r, ids):
        n["i"] += 1
        if n["i"] == 2:
            raise RuntimeError("SECRET-VALUE")
        return real(r, ids)
    monkeypatch.setattr(importer, "_clean_row", flaky)
    run(db_path, dirs)
    assert fetch_all(db_path) == [] and fetch_all(db_path, "SELECT * FROM imported_files") == []
    assert (dirs["error"] / "a.csv").exists()
    # AC-4: 例外本文はアラートに含まれない
    assert discord == [{"error_type": "import_failed", "count": 1, "file_name": "a.csv", "record_id": None}]
    assert "SECRET" not in str(discord)


# ---- AC-4: Discordの内容 ----
def test_ac4_alert_payload_contains_only_safe_fields(monkeypatch):
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://example.invalid/hook")
    sent = []

    class Resp:
        def raise_for_status(self):
            pass
    monkeypatch.setattr(alert.requests, "post", lambda url, json, timeout: sent.append(json) or Resp())

    alert.send_safe_discord_alert("rows_skipped", count=3, file_name="C:/x/@everyone`ht.csv", record_id=7)

    msg = sent[0]["content"]
    assert msg == "【例外ダッシュボード】エラー種別: rows_skipped / ファイル: @everyoneht.csv / 件数: 3 / record_id: 7"
    assert sent[0]["allowed_mentions"] == {"parse": []}


def test_ac4_alert_rejects_free_text_error_type_and_survives_send_failure(monkeypatch, caplog):
    assert "unknown" in alert.build_alert_message("Traceback: 山田太郎 failed")
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://example.invalid/secret-token")

    def boom(*a, **k):
        raise RuntimeError("https://example.invalid/secret-token")
    monkeypatch.setattr(alert.requests, "post", boom)
    alert.send_safe_discord_alert("x")  # 例外を投げない
    assert "secret-token" not in caplog.text  # 例外本文(URL含む)はログにも出さない


def test_ac4_csv_values_never_reach_alerts(db_path, dirs, discord):
    write_csv(dirs["inbox"] / "s.csv", row(consignee="", driver="DRV-SECRETNAME"),
              row("100000000002", consignee="SECRET届け先"))
    run(db_path, dirs)
    assert discord and "SECRET" not in str(discord)


# ---- 合成データ生成 ----
def test_generator_is_deterministic_and_has_reexception_every_file(tmp_path, db_path, dirs):
    a = generate_files(tmp_path / "a", days=3, seed=42)
    b = generate_files(tmp_path / "b", days=3, seed=42)
    assert [p.read_bytes() for p in a] == [p.read_bytes() for p in b]
    assert not list((tmp_path / "a").glob("*.tmp"))
    for p in a:
        lines = p.read_text(encoding="utf-8").splitlines()[1:]
        assert len(lines) == 100
        exc = [ln.split(",") for ln in lines if ln.split(",")[4] != "配達完了"]
        by_no = {}
        for c in exc:
            by_no.setdefault(c[0], set()).add(c[3])
        assert any(len(t) >= 2 for t in by_no.values()), "再例外が1件も無い"
    # 生成物はそのまま取り込める
    for p in a:
        shutil.copy(p, dirs["inbox"] / p.name)
    res = run(db_path, dirs)
    assert res["files_imported"] == 3 and res["rows_inserted"] == 15 and res["rows_skipped_invalid"] == 0


def test_generator_anomaly_modes(db_path, dirs, discord):
    generate_files(dirs["inbox"], anomaly="bad_header", start=date(2026, 10, 1))
    generate_files(dirs["inbox"], anomaly="missing_values", start=date(2026, 10, 2))
    res = run(db_path, dirs)
    assert res["files_error"] == 1 and res["files_imported"] == 1 and res["rows_skipped_invalid"] == 2
