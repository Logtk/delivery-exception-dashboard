# CHANGELOG

## 2026-10-01

- 案件フォルダを新規作成(`new-case-scaffold`)。
- Gemini Pro 作成の仕様書001(v1)を受領・レビューし **returned**。位置づけは運用者決定で「C:\Dev\Claude 側の理想解PoC、合成データのみ」に確定。差し戻し事項 R1〜R7 は `docs/specs/001_exception_approval_dashboard.md` 末尾を参照。
- 仕様書001(v2)を受領・レビューし再び **returned**。R2(複合キー)・R6(PDF出力のみ)は反映済み。入力CSVスキーマ、ファイル管理(R4)、DB側での二重実行防止、Discordに送る項目の限定、PDFライブラリが未定義のため差し戻した(A〜G)。v1 は `docs/specs/_history/` へ退避。
- 仕様書001(v3)を受領・レビューし **approved**。差し戻し事項 A〜G は全て反映済み。v3 で後退した点(再配達のAC・updated_at の削除、Tailscale の再記載)と細かな食い違い(PDFファイル名の日時が生成日時か発生日時か、等)は、仕様書末尾の「実装時の解釈 I1〜I11」で補う。v2 は `docs/specs/_history/` へ退避。

- 仕様書001(v3)を実装(テスト31件全件パス)。構成は Streamlit + SQLite + reportlab(内蔵CIDフォント HeiseiKakuGo-W5)、LLM不使用。
  - `generate_mock_data.py`: シード固定、`.csv.tmp`→`.csv`リネーム、各ファイルに再例外を最低1件、`--anomaly`(bad_header/missing_values/unknown_shipper/bad_datetime)。
  - `src/importer.py`: SHA-256重複検知(重複はarchiveへ、アラートなし=I6)、ヘッダー/文字コード/CSV構造不正はerror/へ、欠損行はスキップして件数通知、1ファイル1トランザクションでコミット後に移動(I8)。
  - `src/approval.py`: `UPDATE ... WHERE process_status IN ('pending','error')`の更新件数でロック判定(8スレッド同時承認でも1件のみ成功しPDFは1つ)。通知要→processing→PDF成功でcompleted/失敗でerror、通知不要は即completed(I5)。滞留processingの復旧は画面描画のたびと取り込み実行時に呼ぶ(I4)。
  - `src/pdf_report.py`: ファイル名は`{tracking_no}_{発生日時YYYYMMDDHHMMSS}.pdf`(I2)、`.tmp`に書いて`os.replace`で同名上書き。
  - `src/alert.py`: ファイル名・エラー種別・件数・record_idのみ送信。error_typeは英小文字の固定語彙のみ許可、`allowed_mentions`でメンション無効化、送信失敗時もログには例外型名のみ。
  - `app.py`(未処理/完了の2タブ)、`main.py`(init-db / import [--watch秒] / recover)。
- 仕様書に無い防御として、伝票番号を`[0-9A-Za-z-]{1,32}`に限定(PDFファイル名に使うためパス操作文字を排除)、各項目200文字上限、DB側にCHECK制約を追加。
- 未実施: GitHub公開、タスクスケジューラ登録(I3により手動CLI運用)。

- Streamlit実画面を実ブラウザで操作確認(行選択→入力→承認→完了タブでPDFダウンロード、通知不要、error行の警告)し、AppTestでは見つからなかった不具合を3件修正(テスト32件):
  - **承認後に`IndexError`で画面が落ちる**: 承認で未処理が1件減っても前回の選択行番号が残り`rows[idx]`が範囲外になった。範囲内に収まる場合は一覧が詰まって**別の伝票が選択状態になる**(誤承認につながる)ため、より危険。承認のたびに`st.dataframe`のkeyを変える(`session_state["table_gen"]`)ことで選択を必ずリセットし、`_selected`にも範囲ガードを追加。
  - **ボタン文言が選択に追従しない**: 通知要否のラジオが`st.form`内で再描画されず、「通知要」を選んでも「通知不要として保存」のままだった(処理自体は選択値で動く)。ラジオをフォームの外へ出した。
  - **承認後に結果メッセージが出ない/一覧が古いまま**: 承認後は`st.rerun()`し、結果はsession_stateの`flash`経由で再描画後に1回だけ表示する。
  - 未確認: 実際にPDF生成が失敗した場合の画面(error行を手でDBに作り、警告文と一覧表示のみ確認。再試行承認のロジックはpytest済み)。

- iPhone・PCから開けるようにした(常駐化+Tailscale serve)。`Field_Label_Generator`の方式を移植: `scripts/start-with-serve.ps1`が`streamlit run app.py`を`127.0.0.1:3018`(LAN非公開)で起動し`tailscale serve --https=8448`で公開、5分ごとにヘルスチェックして落ちていれば再起動。`scripts/setup-mobile.ps1`(管理者PowerShellで1回実行)がタスク`delivery-exception-dashboard-web`(SYSTEM権限・PC起動30秒後)を登録。URL: tailnet限定のHTTPS(ポート8448)。ポート使用状況は 3012=443, 3013=8443, 3014=8444, 3015=8445, 3016=8446, 3017=8447, 3018=8448。取り込み(`main.py import`)は仕様I3どおり手動CLIのまま。HTTP 200・静的ファイル200・websocket 101(httpsオリジン)をcurlで確認済み。

- GitHub Public公開(2026-10-01、`Logtk/delivery-exception-dashboard`)。公開前に匿名化チェック(実名・Tailnetホスト名・勤務先の記述・ローカルのユーザー名パスを除去、README に匿名化宣言を追加)。PythonのパスはGit管理外の`scripts/python_path.txt`に分離(無ければPATH上のpython)。
