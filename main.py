"""取り込みバッチ等のCLI(手動実行。仕様書I3)。

  python main.py init-db     DB作成+合成荷主マスタ投入
  python main.py import      inbox/ のCSVを取り込む(--watch 秒 で繰り返しポーリング)
  python main.py recover     processing滞留レコードをerrorへ戻す
"""
import argparse
import logging
import time

from config import load_settings
from src import db
from src.approval import recover_stuck_processing_records
from src.importer import poll_and_import_csv


def _setup_logging(log_dir) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[logging.FileHandler(log_dir / "app.log", encoding="utf-8"), logging.StreamHandler()],
    )


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-db")
    imp = sub.add_parser("import")
    imp.add_argument("--watch", type=int, default=0, help="N秒間隔で繰り返す(0なら1回)")
    sub.add_parser("recover")
    args = p.parse_args()

    s = load_settings()
    _setup_logging(s.log_dir)

    if args.cmd == "init-db":
        from generate_mock_data import SHIPPERS
        db.init_db(s.db_path)
        print(f"荷主マスタ {db.seed_shipper_master(SHIPPERS, s.db_path)} 社を投入: {s.db_path}")
    elif args.cmd == "import":
        db.init_db(s.db_path)
        while True:
            recover_stuck_processing_records(s.stuck_timeout_minutes, s.db_path)  # I4
            print(poll_and_import_csv(s.inbox_dir, s.archive_dir, s.error_dir, s.db_path))
            if not args.watch:
                break
            time.sleep(args.watch)
    elif args.cmd == "recover":
        print(f"{recover_stuck_processing_records(s.stuck_timeout_minutes, s.db_path)} 件を error に戻しました")


if __name__ == "__main__":
    main()
