"""合成HT実績CSVの生成(実データは一切使わない)。

例: python generate_mock_data.py --days 3 --out inbox
    python generate_mock_data.py --days 1 --anomaly bad_header
"""
import argparse
import csv
import os
import random
from datetime import date, datetime, timedelta
from pathlib import Path

from src.importer import REQUIRED_COLUMNS

# 合成荷主マスタ(3社)。名称・連絡先はすべて架空
SHIPPERS = [
    {"shipper_id": "SHP-001", "shipper_name": "サンプル精機株式会社",
     "destination_name": "サンプル精機 物流サポートセンター 御中",
     "contact_display_value": "FAX 00-0000-0001", "default_notify_flag": True},
    {"shipper_id": "SHP-002", "shipper_name": "テスト電子工業株式会社",
     "destination_name": "テスト電子 出荷管理課 御中",
     "contact_display_value": "FAX 00-0000-0002", "default_notify_flag": True},
    {"shipper_id": "SHP-003", "shipper_name": "ダミー医療機器株式会社",
     "destination_name": "ダミー医療機器 カスタマーデスク 御中",
     "contact_display_value": "mail: desk@example.invalid", "default_notify_flag": False},
]

CONSIGNEES = [f"届け先{c}株式会社" for c in "ABCDEFGHIJKLMNOPQRST"]
STATUS_WEIGHTS = [("不在", 60), ("受取拒否", 30), ("住所不明", 10)]
ANOMALIES = ("none", "bad_header", "missing_values", "unknown_shipper", "bad_datetime")


def _fmt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def generate_rows(day: date, rows: int, rng: random.Random, exception_rate: float = 0.05,
                  reexception_rate: float = 0.05) -> list[dict]:
    """1日分の行を生成する。再例外(同一伝票・別日時)は最低1件含める(I1)。"""
    n_exc = max(2, round(rows * exception_rate))
    n_re = max(1, round(n_exc * reexception_rate))
    used: set[str] = set()

    def tracking() -> str:
        while True:
            t = f"{rng.randint(10**11, 10**12 - 1)}"
            if t not in used:
                used.add(t)
                return t

    base = datetime(day.year, day.month, day.day)
    out: list[dict] = []
    originals = []
    for i in range(rows - n_re):
        is_exc = i < n_exc - n_re
        row = {
            "tracking_no": tracking(),
            "shipper_id": rng.choice(SHIPPERS)["shipper_id"],
            "consignee_name": rng.choice(CONSIGNEES),
            "occurrence_time": _fmt(base + timedelta(hours=rng.randint(8, 16),
                                                     minutes=rng.randint(0, 59),
                                                     seconds=rng.randint(0, 59))),
            "ht_status": rng.choices([s for s, _ in STATUS_WEIGHTS],
                                     [w for _, w in STATUS_WEIGHTS])[0] if is_exc else "配達完了",
            "driver_id": f"DRV-{rng.randint(1, 30):03d}",
        }
        out.append(row)
        if is_exc:
            originals.append(row)
    # 再配達でもう一度例外になったケース: 同じ伝票・荷主・届け先で、数時間後の別日時
    for _ in range(n_re):
        src = rng.choice(originals)
        t = datetime.strptime(src["occurrence_time"], "%Y-%m-%d %H:%M:%S")
        out.append({**src,
                    "occurrence_time": _fmt(t + timedelta(hours=rng.randint(2, 4))),
                    "ht_status": rng.choices([s for s, _ in STATUS_WEIGHTS],
                                             [w for _, w in STATUS_WEIGHTS])[0]})
    out.sort(key=lambda r: r["occurrence_time"])
    return out


def _apply_anomaly(rows: list[dict], anomaly: str) -> list[dict]:
    exc = [r for r in rows if r["ht_status"] != "配達完了"]
    if anomaly == "missing_values":
        exc[0]["consignee_name"] = ""
        exc[1]["driver_id"] = ""
    elif anomaly == "unknown_shipper":
        exc[0]["shipper_id"] = "SHP-999"
    elif anomaly == "bad_datetime":
        exc[0]["occurrence_time"] = "2026/10/01 25:99"
    return rows


def write_csv_atomic(path: Path, rows: list[dict], header: list[str]) -> None:
    """`.csv.tmp`に書いてから `.csv` へリネーム(書き込み途中のファイルを取り込ませない)。"""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        for r in rows:
            w.writerow([r[c] for c in REQUIRED_COLUMNS])
    os.replace(tmp, path)


def generate_files(out_dir: Path, days: int = 1, rows: int = 100, seed: int = 42,
                   start: date | None = None, anomaly: str = "none") -> list[Path]:
    if anomaly not in ANOMALIES:
        raise ValueError(f"anomaly must be one of {ANOMALIES}")
    rng = random.Random(seed)
    start = start or date(2026, 10, 1)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for d in range(days):
        day = start + timedelta(days=d)
        data = _apply_anomaly(generate_rows(day, rows, rng), anomaly)
        header = list(REQUIRED_COLUMNS)
        if anomaly == "bad_header":
            header[0] = "slip_no"
        path = out_dir / f"ht_export_{day:%Y%m%d}.csv"
        write_csv_atomic(path, data, header)
        paths.append(path)
    return paths


def main() -> None:
    p = argparse.ArgumentParser(description="合成HT実績CSVを生成する")
    p.add_argument("--out", type=Path, default=Path("inbox"))
    p.add_argument("--days", type=int, default=1)
    p.add_argument("--rows", type=int, default=100, help="1日あたりの行数")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--start", type=date.fromisoformat, default=None, help="開始日 YYYY-MM-DD")
    p.add_argument("--anomaly", choices=ANOMALIES, default="none")
    a = p.parse_args()
    for path in generate_files(a.out, a.days, a.rows, a.seed, a.start, a.anomaly):
        print(path)


if __name__ == "__main__":
    main()
