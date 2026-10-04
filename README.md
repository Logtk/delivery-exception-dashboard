# Delivery_exception_dashboard

配送の例外(不在・入館拒否・移転先不明など)を、事務所担当者が画面上で詳細を補い、通知が必要なものだけを承認して発荷主向けの通知データを作るダッシュボードのPoC。

## 位置づけ

- **理想解のPoC**(2026-10-01、運用者決定)。実務の現場ではなく、構成案を示すための試作であり、実運用ツールではない。
- 入力のHT実績データは**すべて合成データ**(実在の荷主名・届け先・ドライバー名・伝票番号は使わない)。
- 想定構成: Python + Streamlit + SQLite(LLM不使用。判定はすべて決定論的ロジック)。

## 使い方

```
pip install -r requirements.txt
python main.py init-db                      # DB作成+合成荷主マスタ3社を投入
python generate_mock_data.py --days 3       # inbox/ に合成CSVを生成
python main.py import                       # 取り込み(archive/ へ移動、異常は error/ へ)
streamlit run app.py                        # ダッシュボード(PDFは output/ に出力)
python -m pytest                            # テスト(Discordはモック、実ネットワークなし)
```

## 匿名化・合成データの宣言

- 荷主名・届け先名・伝票番号・ドライバー名はすべて架空(`generate_mock_data.py`がシード固定の乱数で生成)。実在の企業・個人・実績値は一切含まない。
- 荷主連絡先も架空値(`00-0000-0001`、`example.invalid`)。件数・比率は「ありうる一例」であり実測値ではない。
- 取り込み済みファイルはSHA-256で重複判定する。DBやPDFはGit管理しない(`.gitignore`)。

## 状態

- 仕様書001(v3)の実装済み。実装時の解釈と経緯は [docs/CHANGELOG.md](docs/CHANGELOG.md)、仕様は [docs/specs/001_exception_approval_dashboard.md](docs/specs/001_exception_approval_dashboard.md)。
- Discord通知は`.env`の`DISCORD_WEBHOOK_URL`が空ならログ出力のみ。

## GitHub / タスクスケジューラ / 外部連携

- GitHub(Public、2026-10-01公開、匿名化チェック済み): https://github.com/Logtk/delivery-exception-dashboard
- タスクスケジューラ: `delivery-exception-dashboard-web`(ダッシュボード常駐用、SYSTEM権限・起動時)。取り込みは仕様I3により手動CLI運用のまま
- スマホ/PCからのアクセス: `https://<自分のTailnetのホスト名>:8448/`(Tailscale限定)。初回のみ管理者PowerShellで `powershell -ExecutionPolicy Bypass -File scripts\setup-mobile.ps1`
- Discord: 異常系アラートで使う想定(実データ相当の値は載せない)
