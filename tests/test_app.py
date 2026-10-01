"""画面のスモークテスト(Streamlit AppTest)。DB・出力先は一時ディレクトリに向ける。"""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from conftest import fetch_all, row, write_csv
from generate_mock_data import SHIPPERS
from src import db
from src.importer import poll_and_import_csv

APP = str(Path(__file__).resolve().parent.parent / "app.py")


@pytest.fixture
def app_env(tmp_path, monkeypatch, dirs):
    p = tmp_path / "app.db"
    db.init_db(p)
    db.seed_shipper_master(SHIPPERS, p)
    monkeypatch.setenv("EXCEPTION_DB_PATH", str(p))
    monkeypatch.setenv("EXCEPTION_OUTPUT_DIR", str(dirs["output"]))
    return p


def test_empty_db_renders_without_error(app_env):
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    assert [t.label for t in at.tabs] == ["未処理", "完了"]
    assert at.success[0].value == "未処理の例外はありません。"


def test_records_listed_in_todo_tab(app_env, dirs):
    write_csv(dirs["inbox"] / "a.csv", row(), row("100000000002", status="受取拒否"))
    poll_and_import_csv(dirs["inbox"], dirs["archive"], dirs["error"], app_env)
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    assert len(fetch_all(app_env)) == 2


def test_flash_message_shown_once_after_rerun(app_env, dirs):
    """承認後はst.rerun()するため、結果メッセージはsession_state経由で再描画後に1回だけ表示する。"""
    write_csv(dirs["inbox"] / "a.csv", row())
    poll_and_import_csv(dirs["inbox"], dirs["archive"], dirs["error"], app_env)
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["flash"] = ("success", "通知不要として完了しました。")
    at.run()
    assert not at.exception
    assert "通知不要として完了しました。" in [s.value for s in at.success]
    at.run()
    assert "通知不要として完了しました。" not in [s.value for s in at.success]
