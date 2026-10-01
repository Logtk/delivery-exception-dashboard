"""Discordアラート。ファイル名・エラー種別・件数・record_idだけを固定フォーマットで送る。

例外本文(str(e))やCSVの値(伝票番号・届け先名等)は混入させない。
"""
import logging
import re

import requests

from config import load_settings

logger = logging.getLogger(__name__)

_ERROR_TYPE_RE = re.compile(r"^[a-z0-9_]{1,40}$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f`]")


def _safe_file_name(name: str) -> str:
    base = _CONTROL_RE.sub("", name.replace("\\", "/").rsplit("/", 1)[-1])
    return base[:100]


def build_alert_message(
    error_type: str, count: int = 0, file_name: str = "", record_id: int | None = None
) -> str:
    if not _ERROR_TYPE_RE.match(error_type or ""):
        error_type = "unknown"
    parts = [f"エラー種別: {error_type}"]
    if file_name:
        parts.append(f"ファイル: {_safe_file_name(file_name)}")
    parts.append(f"件数: {int(count)}")
    if record_id is not None:
        parts.append(f"record_id: {int(record_id)}")
    return "【例外ダッシュボード】" + " / ".join(parts)


def send_safe_discord_alert(
    error_type: str, count: int = 0, file_name: str = "", record_id: int | None = None
) -> None:
    """送信に失敗しても呼び出し元を止めない(本処理のエラー対応を妨げないため)。"""
    message = build_alert_message(error_type, count, file_name, record_id)
    url = load_settings().discord_webhook_url
    if not url:
        logger.warning("Discord Webhook未設定のため送信せずログのみ: %s", message)
        return
    try:
        resp = requests.post(
            url,
            # メンション注入の防止(ファイル名に@everyone等が含まれても通知を飛ばさない)
            json={"content": message, "allowed_mentions": {"parse": []}},
            timeout=10,
        )
        resp.raise_for_status()
    except Exception as e:  # noqa: BLE001 - 例外本文は記録しない(型名のみ)
        logger.error("Discordアラート送信に失敗: %s", type(e).__name__)
