import pytest

from generate_mock_data import SHIPPERS
from src import alert, db


@pytest.fixture(autouse=True)
def _no_real_network(monkeypatch):
    """Discord Webhookを実際に叩かない(テスト中のrequests.postは常に失敗させる)。"""
    def boom(*a, **k):
        raise AssertionError("テスト中に実ネットワーク送信が呼ばれた")
    monkeypatch.setattr(alert.requests, "post", boom)
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "")


@pytest.fixture
def discord(monkeypatch):
    """send_safe_discord_alert をモックし、呼び出しを記録する。"""
    calls = []
    monkeypatch.setattr(
        alert, "send_safe_discord_alert",
        lambda error_type, count=0, file_name="", record_id=None:
            calls.append({"error_type": error_type, "count": count,
                          "file_name": file_name, "record_id": record_id}),
    )
    return calls


@pytest.fixture
def db_path(tmp_path):
    p = tmp_path / "test.db"
    db.init_db(p)
    db.seed_shipper_master(SHIPPERS, p)
    return p


@pytest.fixture
def dirs(tmp_path):
    d = {k: tmp_path / k for k in ("inbox", "archive", "error", "output")}
    for p in d.values():
        p.mkdir()
    return d


HEADER = "tracking_no,shipper_id,consignee_name,occurrence_time,ht_status,driver_id"


def write_csv(path, *rows, header=HEADER):
    path.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    return path


def row(tracking="100000000001", shipper="SHP-001", consignee="届け先A", time="2026-10-01 14:30:00",
        status="不在", driver="DRV-001"):
    return ",".join([tracking, shipper, consignee, time, status, driver])


def fetch_all(db_path, sql="SELECT * FROM exceptions ORDER BY id", args=()):
    conn = db.connect(db_path)
    try:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


@pytest.fixture
def one_record(db_path, dirs):
    """pending の例外を1件作って id を返す。"""
    from src.importer import poll_and_import_csv
    write_csv(dirs["inbox"] / "a.csv", row())
    poll_and_import_csv(dirs["inbox"], dirs["archive"], dirs["error"], db_path)
    return fetch_all(db_path)[0]["id"]
