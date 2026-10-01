"""HT実績CSVの取り込み(差分検知+ハッシュ管理)。

方針(仕様書I1・I6〜I8):
- 対象は `.csv` のみ(`.tmp`は書き込み中とみなして無視)
- SHA-256が imported_files にあれば取り込まず archive/ へ移す(正常な置き直しとして扱い、アラートなし)
- ヘッダー不一致・文字コード不正・CSV構造不正は取り込まず error/ へ隔離しアラート
- 必須値欠け・荷主マスタに無いID・不正な日時の行はその行だけスキップし、件数をアラート
- 1ファイル分の行INSERTと imported_files 記録は1トランザクション。ファイル移動はコミット後
"""
import csv
import hashlib
import io
import logging
import re
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

from src import alert
from src.db import TS_FMT, connect, now_str

logger = logging.getLogger(__name__)

REQUIRED_COLUMNS = (
    "tracking_no",
    "shipper_id",
    "consignee_name",
    "occurrence_time",
    "ht_status",
    "driver_id",
)
TARGET_STATUSES = ("不在", "受取拒否", "住所不明")

# 伝票番号はPDFファイル名に使うため、安全な文字のみ許可する(パス操作文字の混入防止)
_TRACKING_RE = re.compile(r"^[0-9A-Za-z-]{1,32}$")
_MAX_TEXT_LEN = 200


class _FileRejected(Exception):
    """ファイル単位で取り込めない場合。error_type は固定語彙のみ(CSVの値を入れない)。"""

    def __init__(self, error_type: str):
        super().__init__(error_type)
        self.error_type = error_type


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _move(src: Path, dest_dir: Path, file_hash: str) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    if dest.exists():
        dest = dest_dir / f"{src.stem}_{file_hash[:8]}{src.suffix}"
    shutil.move(str(src), str(dest))
    return dest


def _clean_row(row: dict, shipper_ids: set[str]) -> tuple[str, dict | None]:
    """戻り値: (判定, 正規化済み行)。判定は 'ok' | 'skip_status' | 'invalid'。"""
    if None in row:  # 列数が多い行
        return "invalid", None
    vals = {k: (row.get(k) or "").strip() for k in REQUIRED_COLUMNS}

    status = vals["ht_status"]
    if status and status not in TARGET_STATUSES:
        return "skip_status", None  # 配達完了など対象外は読み飛ばし(欠損扱いにしない)

    if any(not v for v in vals.values()):
        return "invalid", None
    if any(len(v) > _MAX_TEXT_LEN for v in vals.values()):
        return "invalid", None
    if not _TRACKING_RE.match(vals["tracking_no"]):
        return "invalid", None
    if vals["shipper_id"] not in shipper_ids:  # I7
        return "invalid", None
    try:
        vals["occurrence_time"] = datetime.strptime(
            vals["occurrence_time"], TS_FMT
        ).strftime(TS_FMT)
    except ValueError:
        return "invalid", None
    return "ok", vals


def _parse(data: bytes) -> list[dict]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _FileRejected("decode_error")
    try:
        reader = csv.DictReader(io.StringIO(text, newline=""))
        names = reader.fieldnames
        if not names or len(names) != len(REQUIRED_COLUMNS) or set(names) != set(REQUIRED_COLUMNS):
            raise _FileRejected("header_error")
        return list(reader)
    except csv.Error:
        raise _FileRejected("csv_parse_error")


def _import_one(conn: sqlite3.Connection, path: Path, data: bytes, file_hash: str) -> dict:
    """1ファイルを1トランザクションで取り込む。重複ハッシュなら {'duplicate': True}。"""
    rows = _parse(data)  # ここで拒否されればDBには触れない
    stats = {"inserted": 0, "duplicate_rows": 0, "skipped_invalid": 0, "skipped_status": 0}
    now = now_str()

    conn.execute("BEGIN IMMEDIATE")
    try:
        # 書き込みロック取得後に再確認(同時実行でも二重取り込みしない)
        if conn.execute(
            "SELECT 1 FROM imported_files WHERE file_hash = ?", (file_hash,)
        ).fetchone():
            conn.execute("ROLLBACK")
            return {"duplicate": True}

        shipper_ids = {r[0] for r in conn.execute("SELECT shipper_id FROM shipper_master")}
        for row in rows:
            verdict, vals = _clean_row(row, shipper_ids)
            if verdict == "skip_status":
                stats["skipped_status"] += 1
            elif verdict == "invalid":
                stats["skipped_invalid"] += 1
            else:
                cur = conn.execute(
                    "INSERT OR IGNORE INTO exceptions "
                    "(tracking_no, shipper_id, consignee_name, ht_status, occurrence_time, "
                    " driver_id, process_status, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?)",
                    (
                        vals["tracking_no"], vals["shipper_id"], vals["consignee_name"],
                        vals["ht_status"], vals["occurrence_time"], vals["driver_id"], now, now,
                    ),
                )
                if cur.rowcount == 1:
                    stats["inserted"] += 1
                else:
                    stats["duplicate_rows"] += 1

        conn.execute(
            "INSERT INTO imported_files (file_hash, file_name, imported_at) VALUES (?, ?, ?)",
            (file_hash, path.name, now),
        )
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return stats


def poll_and_import_csv(
    target_dir: Path, archive_dir: Path, error_dir: Path, db_path: Path | None = None
) -> dict:
    target_dir, archive_dir, error_dir = Path(target_dir), Path(archive_dir), Path(error_dir)
    result = {
        "files_imported": 0,
        "files_duplicate": 0,
        "files_error": 0,
        "rows_inserted": 0,
        "rows_duplicate": 0,
        "rows_skipped_invalid": 0,
        "rows_skipped_status": 0,
    }
    if not target_dir.exists():
        return result

    conn = connect(db_path)
    try:
        for path in sorted(p for p in target_dir.iterdir() if p.is_file() and p.suffix.lower() == ".csv"):
            file_hash = ""
            try:
                data = path.read_bytes()
                file_hash = _sha256(data)
                stats = _import_one(conn, path, data, file_hash)
            except _FileRejected as e:
                result["files_error"] += 1
                alert.send_safe_discord_alert(e.error_type, count=1, file_name=path.name)
                _safe_move(path, error_dir, file_hash)
                continue
            except Exception as e:  # noqa: BLE001
                logger.error("取り込み中に予期しないエラー: %s (%s)", path.name, type(e).__name__)
                result["files_error"] += 1
                alert.send_safe_discord_alert("import_failed", count=1, file_name=path.name)
                _safe_move(path, error_dir, file_hash)
                continue

            if stats.get("duplicate"):
                # I6: 取り込まず archive/ へ。正常な置き直しなのでDiscordには送らない
                logger.info("取り込み済みハッシュのためアーカイブのみ: %s", path.name)
                result["files_duplicate"] += 1
                _safe_move(path, archive_dir, file_hash)
                continue

            result["files_imported"] += 1
            result["rows_inserted"] += stats["inserted"]
            result["rows_duplicate"] += stats["duplicate_rows"]
            result["rows_skipped_invalid"] += stats["skipped_invalid"]
            result["rows_skipped_status"] += stats["skipped_status"]
            if stats["skipped_invalid"]:
                alert.send_safe_discord_alert(
                    "rows_skipped", count=stats["skipped_invalid"], file_name=path.name
                )
            _safe_move(path, archive_dir, file_hash)  # I8: コミット後に移動
    finally:
        conn.close()
    return result


def _safe_move(path: Path, dest_dir: Path, file_hash: str) -> None:
    """移動失敗は次回ポーリングで救済される(取り込み済みならハッシュ検知→archive行き)ためアラートのみ。"""
    try:
        _move(path, dest_dir, file_hash or "nohash")
    except OSError as e:
        logger.error("ファイル移動に失敗: %s (%s)", path.name, type(e).__name__)
        alert.send_safe_discord_alert("file_move_failed", count=1, file_name=path.name)
