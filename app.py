"""例外対応・承認ダッシュボード(Streamlit)。 起動: streamlit run app.py"""
import pandas as pd
import streamlit as st

from config import load_settings
from src import db
from src.approval import approve_exception, recover_stuck_processing_records
from src.pdf_report import pdf_filename
from src.queries import count_by_status, list_exceptions

from pathlib import Path

from PIL import Image

# アイコンは _ops/app_icons/generate.py で生成(全アプリ共通デザイン)。タブとホーム画面用
_ICON = Path(__file__).resolve().parent / "assets" / "icon-512.png"
st.set_page_config(page_title="例外対応ダッシュボード", page_icon=Image.open(_ICON), layout="wide")
settings = load_settings()
db.init_db(settings.db_path)

# I4: Streamlitには「起動時」が無いため、描画のたびに滞留復旧を呼ぶ(軽いUPDATE1本)
recovered = recover_stuck_processing_records(settings.stuck_timeout_minutes, settings.db_path)
if recovered:
    st.warning(f"処理中のまま止まっていた {recovered} 件をエラーに戻しました。再試行できます。")

STATUS_LABEL = {"pending": "未処理", "error": "エラー(再試行可)", "completed": "完了", "processing": "処理中"}


def _table(rows: list[dict], with_approval: bool = False) -> pd.DataFrame:
    cols = {
        "id": "ID", "process_status": "状態", "shipper_name": "荷主", "tracking_no": "伝票番号",
        "consignee_name": "届け先", "ht_status": "HT状況", "occurrence_time": "発生日時",
    }
    if with_approval:
        cols.update({"notification_required": "通知", "approved_by": "承認者", "approved_at": "承認日時"})
    df = pd.DataFrame(rows, columns=list(cols)).rename(columns=cols)
    df["状態"] = df["状態"].map(STATUS_LABEL)
    if with_approval:
        df["通知"] = df["通知"].map({1: "要", 0: "不要"})
    return df


def _selected(rows: list[dict], key: str, with_approval: bool = False) -> dict | None:
    event = st.dataframe(
        _table(rows, with_approval), hide_index=True, width="stretch",
        on_select="rerun", selection_mode="single-row", key=key,
    )
    idx = event.selection.rows
    # 一覧の件数が減った後に古い選択番号が残っても落とさない(別行を指す事故は table_gen で防ぐ)
    return rows[idx[0]] if idx and idx[0] < len(rows) else None


st.title("例外対応ダッシュボード")
st.caption("合成データによる理想解PoC。HTでは「不在」等としか記録できない例外を、事務所で補完し、必要なものだけ通知します。")
# 承認のたびに一覧の行番号がずれるため、テーブルのkeyを変えて選択を必ずリセットする(誤った伝票の選択を防止)
gen = st.session_state.setdefault("table_gen", 0)
flash = st.session_state.pop("flash", None)
if flash:
    getattr(st, flash[0])(flash[1])
processing = count_by_status("processing", settings.db_path)
if processing:
    st.info(f"処理中: {processing} 件(完了またはエラーに自動で変わります)")

tab_todo, tab_done = st.tabs(["未処理", "完了"])

with tab_todo:
    todo = list_exceptions(("pending", "error"), settings.db_path)
    if not todo:
        st.success("未処理の例外はありません。")
    else:
        st.write(f"{len(todo)} 件")
        rec = _selected(todo, f"todo_table_{gen}")
        if rec is None:
            st.caption("一覧の行を選ぶと、詳細入力と承認フォームが開きます。")
        else:
            st.subheader(f"伝票 {rec['tracking_no']}({rec['ht_status']} / {rec['occurrence_time']})")
            if rec["process_status"] == "error":
                st.warning("前回の通知PDF生成に失敗しています。内容を確認して再試行できます。")
            # ラジオはフォーム外に置く(フォーム内だと選択を変えても再描画されずボタン文言が追従しない)
            notify = st.radio(
                "通知要否", ["通知要", "通知不要"], horizontal=True,
                index=0 if rec["default_notify_flag"] else 1, key=f"notify_{rec['id']}",
            )
            with st.form(f"form_{rec['id']}"):
                detail = st.text_area("詳細状況(発荷主へ伝える内容)", value=rec["detail_memo"] or "", max_chars=1000)
                approver = st.text_input("承認者名", key="approver")
                label = "承認して通知PDFを作成" if notify == "通知要" else "通知不要として保存"
                submitted = st.form_submit_button(label, type="primary")
            if submitted:
                if not approver.strip():
                    st.error("承認者名を入力してください。")
                else:
                    res = approve_exception(
                        rec["id"], detail, notify == "通知要", approver, settings.db_path, settings.output_dir
                    )
                    if res.outcome == "conflict":
                        st.session_state["flash"] = ("error", "このレコードは既に別の操作で処理されています。一覧を更新しました。")
                    elif res.outcome == "error":
                        st.session_state["flash"] = ("error", "通知PDFの生成に失敗しました。一覧から再試行できます。")
                    elif res.outcome == "completed_notified":
                        st.session_state["flash"] = ("success", f"通知PDFを出力しました: {res.pdf_path.name}")
                    else:
                        st.session_state["flash"] = ("success", "通知不要として完了しました。")
                    st.session_state["table_gen"] = gen + 1
                    st.rerun()

with tab_done:
    done = list_exceptions(("completed",), settings.db_path)
    st.write(f"{len(done)} 件")
    if done:
        rec = _selected(done, f"done_table_{gen}", with_approval=True)
        if rec and rec["notification_required"]:
            pdf = settings.output_dir / pdf_filename(rec["tracking_no"], rec["occurrence_time"])
            if pdf.exists():
                st.download_button("通知PDFをダウンロード", pdf.read_bytes(), file_name=pdf.name, mime="application/pdf")
            else:
                st.caption("出力済みPDFが見つかりません。")
        if rec and rec["detail_memo"]:
            st.text_area("詳細状況", rec["detail_memo"], disabled=True)
