"""発荷主向け通知PDF(標準フォーマット1種)。reportlab+内蔵CIDフォント(同梱不要)。"""
import os
import re
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from config import load_settings
from src.db import connect

FONT_NAME = "HeiseiKakuGo-W5"
_NON_SAFE = re.compile(r"[^0-9A-Za-z-]")


def pdf_filename(tracking_no: str, occurrence_time: str) -> str:
    """I2: {tracking_no}_{occurrence_time(YYYYMMDDHHMMSS)}.pdf。1レコードに1つに決まり、再試行は同名上書き。"""
    return f"{_NON_SAFE.sub('_', tracking_no)}_{re.sub(r'[^0-9]', '', occurrence_time)}.pdf"


def _style(size: float, **kw) -> ParagraphStyle:
    return ParagraphStyle(
        "s", fontName=FONT_NAME, fontSize=size, leading=size * 1.6, wordWrap="CJK", **kw
    )


def _p(text: str, size: float = 10.5, **kw) -> Paragraph:
    return Paragraph(escape(text or "").replace("\n", "<br/>"), _style(size, **kw))


def generate_notification_pdf(
    record_id: int, db_path: Path | None = None, output_dir: Path | None = None
) -> Path:
    conn = connect(db_path)
    try:
        r = conn.execute(
            "SELECT e.*, s.shipper_name, s.destination_name, s.contact_display_value "
            "FROM exceptions e JOIN shipper_master s ON s.shipper_id = e.shipper_id "
            "WHERE e.id = ?",
            (record_id,),
        ).fetchone()
    finally:
        conn.close()
    if r is None:
        raise LookupError("record_not_found")

    out_dir = Path(output_dir) if output_dir else load_settings().output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    final = out_dir / pdf_filename(r["tracking_no"], r["occurrence_time"])
    tmp = final.with_name(final.name + ".tmp")

    try:
        pdfmetrics.registerFont(UnicodeCIDFont(FONT_NAME))
    except KeyError:
        pass  # 登録済み

    doc = SimpleDocTemplate(
        str(tmp), pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
        topMargin=20 * mm, bottomMargin=20 * mm, title="配送状況のご報告",
    )
    rows = [
        ["伝票番号", r["tracking_no"]],
        ["届け先", r["consignee_name"]],
        ["発生日時", r["occurrence_time"]],
        ["配送状況", r["ht_status"]],
        ["詳細状況", r["detail_memo"] or "(記載なし)"],
        ["ご担当(当社)", r["approved_by"] or ""],
    ]
    table = Table([[_p(k, 10), _p(v)] for k, v in rows], colWidths=[35 * mm, 135 * mm])
    table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("BACKGROUND", (0, 0), (0, -1), colors.whitesmoke),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story = [
        _p(r["destination_name"], 12),
        Spacer(1, 4 * mm),
        _p("配送状況のご報告", 16, alignment=1),
        Spacer(1, 6 * mm),
        _p("下記の通り、配送時に例外が発生いたしましたのでご報告申し上げます。"),
        Spacer(1, 4 * mm),
        table,
        Spacer(1, 6 * mm),
        _p(f"宛先連絡先: {r['contact_display_value']}", 9),
        _p("※本書は合成データによるPoCで出力した帳票です。", 8),
    ]
    try:
        doc.build(story)
        os.replace(tmp, final)  # 同名は上書き(冪等)。書き込み途中のPDFを最終名で残さない
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return final
