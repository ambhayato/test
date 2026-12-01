# 月次勤怠チェック

OBPM Neo からエクスポートした CSV をもとに、メンバーの勤怠・工数・休暇申請・在宅勤務日数をチェックし、
**指摘一覧・メンバー別連絡文・エビデンス** を出力します。

## Claude Cowork で実行する（推奨）

Cowork では Claude が手元のブラウザ（SSO ログイン済みの Chrome）を操作して CSV を出力し、チェックまで行います。
画面のセレクタ設定（fetch_config.yaml）は不要です。

### 初回セットアップ
1. Claude デスクトップアプリで Cowork を開き、作業フォルダにこの **kintai_check フォルダ** を選択
2. スキルを追加: 設定 → Capabilities（スキル）で `cowork_skill/kintai-check.zip` をアップロード
3. Chrome に Claude in Chrome 拡張を入れ、pkan.sint.co.jp と uq.sint.co.jp に SSO ログインしておく
4. `members.csv` に実際のメンバーを記載

### 毎月の実行
Cowork で「**11月の勤怠チェックをして**」と依頼します（月を省略すると先月）。

- Claude が 5 画面で対象月を検索 → CSV 出力 → `input/YYYY-MM/` に保存 → `check.py` を実行 → 結果を報告
- SSO ログインが切れていたらログインを依頼してくるので、ブラウザでログインしてください
- 画面の操作方法は `site_notes.md` に Claude が書き足していきます（初回は画面を探しながら進めるので時間がかかります）
- 参照と CSV 出力のみ行い、勤怠や申請の変更はしません

定期実行したい場合は、Cowork のスケジュール済みタスクに「先月の勤怠チェックをして」を登録できます
（PC と Claude アプリが起動している間に実行）。

> `fetch.py`（Playwright）による取得は、Cowork を使わない場合の代替手段として残しています。

## チェック項目

| ID | 項目 | 判定内容 |
|----|------|----------|
| C1 | 勤怠入力 | 対象月の全営業日に「出退勤時刻」または「終日休暇の休暇区分」がある |
| C2 | 在宅勤務日数 | 勤務場所が在宅の日数が月 8 日以内（**半日在宅は 0.5 日換算**） |
| C3 | 工数入力 | 実労働時間がある日に業務工数が入力されている |
| C4 | 完了チェック | 勤怠完了・工数完了の両方にチェックが付いている |
| C5 | 勤怠と工数の差異 | 日ごとの実労働時間 = 業務工数（休暇工数を除く） |
| C6 | 有給と申請の一致 | 勤怠の休暇区分と **承認済** 休暇申請が日付・種別とも一致 |
| C7 | 休暇の工数 | 休暇日に休暇工数が正しい時間入力されている（有休 8h / 半休 4h など） |
| C8 | 休日出勤申請 | 土日祝・会社休日に勤務がある日に承認済の休日出勤申請がある |

判定基準（上限日数、半日在宅の表記、休暇種別ごとの時間、休暇の作業コード、許容差など）は `config.yaml` で変更できます。

## 準備（初回のみ）

```bash
pip install -r requirements.txt
```

1. **メンバー**: `members.csv` に記載（`対象` 列が 1 の人だけチェック。異動・退職者は 0 に）
2. **列名**: OBPM Neo の CSV 見出しが `config.yaml` の `columns` と違う場合は右側を書き換え
3. **会社カレンダー**: 年末年始などは `calendar.extra_holidays` に追加

## 手元PCからの自動取得（fetch.py）

OBPM Neo（https://pkan.sint.co.jp/）と申請システム（https://uq.sint.co.jp/）は SSO ログインのため、
**手元 PC** で実行します。SSO ログインだけ開いたブラウザで行い、その後の検索と CSV 出力は自動です。

### 初回セットアップ（Windows）

```bat
pip install -r requirements.txt
```

ブラウザは PC の Microsoft Edge を使います（`fetch_config.yaml` の `browser_channel`）。
Playwright 用のブラウザを別途ダウンロードする必要はありません。

### 画面操作の登録（初回・画面変更時）

`fetch_config.yaml` の各画面の `TODO` を、実際の URL・セレクタに置き換えます。次のコマンドで記録用ブラウザが開くので、
**対象月を入力 → 検索 → CSV出力** まで操作すると、Playwright Inspector にコードが表示されます。

```bat
python fetch.py --record https://pkan.sint.co.jp/
python fetch.py --record https://uq.sint.co.jp/
```

表示されたコード（例: `page.get_by_role("button", name="CSV出力").click()`）を `fetch_config.yaml` に書き写します。

| Inspector のコード | fetch_config.yaml |
|---|---|
| `page.goto("https://pkan.sint.co.jp/xxx")` | `- goto: https://pkan.sint.co.jp/xxx` |
| `page.locator("#targetYm").fill("2026/11")` | `- fill: {selector: "#targetYm", value: "{yyyy}/{mm}"}` |
| `page.get_by_role("button", name="検索").click()` | `- click: "role=button[name='検索']"` |
| `page.get_by_text("CSV出力").click()` | `download: "text=CSV出力"` |

月の部分は `{yyyy}` `{mm}` `{first}` `{last}` などに置き換えると毎月使い回せます。
TODO が残っている画面はスキップされます（その画面だけ手動で CSV を置いても動きます）。

### 毎月の実行

```bat
python fetch.py 2026-11 --check
```

または `月次チェック実行.bat` をダブルクリックします。

1. ブラウザが開くので SSO ログイン（ログイン状態は `.browser_profile/` に保存され、次回は不要なことが多い）
2. ターミナルで Enter → 5 画面の CSV を `input/2026-11/` に保存
3. CSV 出力直前の画面を `input/2026-11/_screenshots/` に保存（エビデンス）
4. そのまま `check.py` が実行され、結果が `output/` に出力されます

取得ログは `input/2026-11/_fetch_log.json` に残ります（取得日時、元のファイル名、画面 URL、失敗理由）。失敗した画面は `*_ERROR.png` で状態を確認できます。

### 無人実行・定期実行（任意）

`--auto` を付けると Enter 待ちをせず、ログイン済みかどうかを自動で判定します。
ログインが切れていればブラウザを開いたまま最大 30 分待ち、ログインすると続きを実行します（`fetch_config.yaml` の `login_wait_minutes`）。
判定精度を上げるため、`logged_in_selector` にログイン後にだけ出る要素（ログアウトボタン等）を設定してください。

```bat
python fetch.py --auto --check      :: 対象月省略 = 先月
auto_run.bat                        :: 上記を実行し logs\ にログを保存
```

手動で `--auto` が問題なく動くことを確認できたら、`register_schedule.bat` で Windows タスクスケジューラに登録できます（初期値: 毎月3日 9:00、PC ログオン中のみ実行）。
解除は `schtasks /Delete /TN "月次勤怠チェック" /F`。

## 毎月の手順（CSV を手動で置く場合）

1. OBPM Neo から対象月の以下 5 ファイルを出力し、`input/YYYY-MM/` に置く

   | ファイル | 内容 | 主な列 |
   |----------|------|--------|
   | attendance.csv | 勤怠（日次） | 社員番号, 日付, 出勤時刻, 退勤時刻, 実労働時間, 勤務場所, 休暇区分 |
   | workload.csv | 工数（日次・作業別） | 社員番号, 日付, プロジェクトコード, 作業コード, 工数 |
   | leave_requests.csv | 休暇申請 | 社員番号, 取得日, 休暇種別, 申請状態 |
   | holiday_work_requests.csv | 休日出勤申請 | 社員番号, 対象日, 申請状態 |
   | completion.csv | 完了チェック状況 | 社員番号, 勤怠完了, 工数完了 |

2. 実行

   ```bash
   python check.py 2026-11
   ```

3. `output/2026-11_<実行日時>/` に結果が出力されます

## 出力（エビデンス）

```
output/2026-11_20261201_093000/
├── 勤怠チェック結果_2026-11.xlsx
│   ├── サマリ          … メンバー × チェック項目の OK/NG 一覧
│   ├── 指摘一覧        … 誤り箇所・指摘文・根拠データ（対応状況/確認者欄つき）
│   ├── C1〜C8 シート   … 各チェックの判定根拠（OK の行も全件残す）
│   └── 実行情報        … 実行日時・実行者・判定ルール・入力ファイルのハッシュ
├── 連絡文/<社員番号>_<氏名>.txt   … そのままメール/Teams で送れる修正依頼文
└── evidence/
    ├── run_info.json              … 実行情報（JSON）
    └── input_snapshot/            … チェック時点の入力 CSV・取得時の画面スクリーンショット・取得ログのコピー
```

- 実行ごとに別フォルダが作られるので、修正後に再チェックすると「指摘 → 修正 → 再確認 OK」の履歴が残ります。
- 入力ファイルは SHA-256 ハッシュを記録しているため、チェック後の差し替えを検知できます。
- `input/`、`output/`、`.browser_profile/`（ログイン情報）は個人情報を含むため Git 管理外（`.gitignore`）です。社内の共有フォルダで保管してください。

## サンプル

`sample_input/2026-11/` に、各チェックの NG ケースを含むダミーデータがあります。

```bash
python check.py 2026-11 --input sample_input/2026-11
```
