# 献立 PDF 解析・検証・公開ワークフロー詳細

このドキュメントでは、`nitkc-ryousyoku` における公式 PDF の取得から、構造化データの抽出・安全性検証・自動公開・異常通知までの一連のワークフローを解説します。

---

## 全体フロー

```mermaid
flowchart TD
    TRIG["トリガー<br/>毎日 0:00 JST / 手動実行 / Issueクローズ"] --> FETCH["1. check_and_process.py<br/>PDF取得・SHA-256比較・期間認識・PNG化"]
    FETCH --> ARCH["files/*.pdf / images/*.png / data/menus.json 更新"]
    ARCH --> EXTRACT["2. extract_menus.py + menu_extract.py<br/>表構造・料理・栄養値の抽出と文字カバレッジ検証"]
    EXTRACT --> MANIFEST{"3a. manifest.json に<br/>原本SHA-256が登録済み?"}
    MANIFEST -->|一致| READY["status: ready<br/>data/parsed/*.json を公開"]
    MANIFEST -->|不一致| MISMATCH["status: review_mismatch<br/>公開保留"]
    MANIFEST -->|未登録| AUTO{"3b. auto_publication.py<br/>自動公開の安全ゲート"}
    AUTO -->|全チェック通過| READY
    AUTO -->|保留・失敗| HELD["status: pending_review / unavailable<br/>旧JSONがあれば削除"]
    READY --> COMMIT["Git コミット & プッシュ"]
    HELD --> COMMIT
    COMMIT --> NOTIFY["4. notify_menu_issues.py<br/>Issue作成・更新 / 解決済みIssueの自動クローズ"]
```

定期実行は [.github/workflows/check-menu.yml](../.github/workflows/check-menu.yml) で定義されており、毎日 `0 15 * * *`（UTC = 日本時間 0:00）、手動実行（`workflow_dispatch`）、および自動作成された異常 Issue のクローズ時（`issues: [closed]`）に起動します。

---

## 1. 公式 PDF の取得・期間認識・画像化（`check_and_process.py`）

1. **取得休止期間の判定（`is_in_skip_period`）**  
   長期休暇等で配信が停止されている期間として設定されている場合、公式 PDF のダウンロードをスキップします（保存済み PDF からの JSON 再抽出は継続します）。
2. **差分検知（SHA-256）**  
   公式 URL から PDF を取得し、`data/last_hash.txt` に記録された前回の SHA-256 と比較します。同一であればダウンロード・画像化処理をスキップします。
3. **対象期間の抽出（`extract_period_from_pdf` / `extract_period_from_text`）**  
   PDF 本文から対象期間を読み取ります。
   - 対応形式：スラッシュ形式（例：`2026/10/26～2026/11/1`）、年月日・曜日付き形式（例：`2026年11月30日 (月) ～ 2026年12月6日 (日)`）、年跨ぎ（12 月〜1 月）
   - 妥当性検証：開始日 ≦ 終了日、期間長が妥当な範囲であること、複数の異なる期間が混在しないことを検証します。確定できない場合は現在日等で補完せずエラーとして停止し、既存アーカイブを保護します。
4. **保存・画像化・一覧更新**  
   - PDF を `ryousyoku/files/YYYYMMDD-YYYYMMDD.pdf` として保存
   - PyMuPDF（`fitz`）で先頭ページを 150 DPI の PNG（`ryousyoku/images/YYYYMMDD-YYYYMMDD.png`）へ変換
   - `ryousyoku/data/menus.json` を更新し、新しい週が先頭になるよう日付降順でソート

---

## 2. 構造化抽出と文字カバレッジ検証（`menu_extract.py`）

`extract_menu(pdf_bytes)` は AI による推測を一切使わず、決定論的な座標計算と検証のみで献立 JSON を生成します。

### 2.1 目視確認済みオーバーライド（`reviewed_overrides/`）
スキャン画像や文字がアウトライン化されていてテキスト層が使えない PDF については、SHA-256 ハッシュが完全一致する場合に限り `reviewed_overrides/*.json` の目視転記データを参照します。同じ日付の別リビジョンや類似 PDF には流用しません。

### 2.2 表の検出と構造チェック
- `page.find_tables()` でページ内の表を検出し、曜日ヘッダー（月〜日等）・日付行・食事行（朝食／昼食／夕食／合計）の位置と整合性を検証します。
- 表の列数・行数や必須ラベルが想定と異なる場合は即座に `ExtractionError` を送出します。

### 2.3 独立文字カバレッジ検証（`verify_text_coverage`）
PDF の `rawdict` から取得した 1 文字単位の座標（`char["bbox"]`）を使い、以下を検証します。
- **1 セル 1 割り当て**: 表のバウンディングボックス内に含まれるすべての文字が、ちょうど 1 つのセルにのみ属すること（セル境界をまたいだ文字落ち・重複を検知）。
- **セル文字カウント一致**: 各セル矩形内から直接収集した文字の `Counter` と、抽出されたセル文字列の `Counter` が完全一致すること。

### 2.4 表外テキスト検証（`check_outside`）
表の外側にあるすべての文字チャンクを検査します。
- 施設名（`香川高専詫間キャンパス学生寮食堂` 等）・表題（`週間献立表` 等）・対象期間表記・定型フッター（`^※仕入れの都合により献立が変更になる(?:場合|こと)があります。?$`）を除去したうえで、残余テキストが空であることを要求します。
- 未知の案内文やお知らせが表外に追加されていた場合は `unclassified_outside_text` として停止し、見落としを防ぎます。

### 2.5 料理・栄養値抽出とスキーマ検証（`validate_result`）
- 朝食の選択肢（`[A]` / `[B]`）と `[共通料理]`、昼食・夕食の料理リスト、栄養値（`energy_kcal`, `protein_g`, `fat_g`, `salt_g`）、セル内の補足注記（`notes`）を抽出します。
- 生成した JSON を [menu-v1.schema.json](../ryousyoku/schemas/menu-v1.schema.json) で検証し、日付の連続性・必須フィールド・非負数値を確認します。

---

## 3. 自動公開の安全ゲート（`auto_publication.py` / `extract_menus.py`）

`extract_archive` は `ryousyoku/files/*.pdf` を新しい順に走査し、週ごとに独立して公開可否を判定します（ある 1 週が失敗しても他の週の公開は維持されます）。

1. **手動照合マニフェスト確認（`review_status`）**  
   `tests/fixtures/menu_expected/manifest.json` に原本 PDF の SHA-256 が登録されている場合、抽出結果の正規化 JSON ハッシュと照合します。一致すれば `ready`、不一致なら `review_mismatch` として保留します。
2. **未登録 PDF に対する自動公開チェック（`validate_automatic`）**  
   新しい週の PDF は、以下の 4 条件をすべて満たした場合のみ `status: ready`（`approval.method: automatic_checks`）として公開します。
   - **文字抽出由来・描画構成**: `source.method == "table_text"` であり、1 ページ構成かつベクタ描画数（`drawings` の要素数合計）が 64 以下であること。
   - **既知レイアウトとの一致**: `known_menu_layouts.json` のプロファイルに対して 2 段階で照合します。
     1. **厳密一致**: ページサイズ・フォント一覧完全一致・セル結合パターン・全セル座標誤差 `±1.5%`（`GEOMETRY_TOLERANCE = 0.015`）以内。
     2. **構造一致フォールバック**: 厳密一致しない場合でも、ページサイズ・行数/列数・セル結合パターン（`None` の位置）が一致し、フォントが許可集合（`ALLOWED_FONTS`: `HGMaruGothicMPRO`, `MS-Gothic`, `MS-PGothic`, `BIZ-UDPGothic`, `BIZ-UDGothic`）の部分集合であり、かつセルの反転がなく全セル座標誤差が `±8%`（`STRUCTURAL_GEOMETRY_TOLERANCE = 0.08`）以内であれば同一テンプレートとみなします。
   - **栄養合計の検算（`total_warnings`）**: 原本記載の 1 日合計（`printed_daily_totals`）と、朝・昼・夕の各選択肢合計が許容差（エネルギー `±2 kcal`、たんぱく質・脂質・食塩相当量 `±0.2 g`）以内で一致すること。
   - **案内文の混入防止（`NOTICE`）**: 料理欄に `イベント` `お知らせ` `休業` `休止` `欠食届` `変更` などの案内表現が含まれていないこと。
3. **非公開週の古い JSON 削除**  
   `status != "ready"` となった週については、過去に同期間で公開されていた JSON があっても削除し、古い版や未検証データが残らないようにします。

---

## 4. 異常通知と Issue 連携（`notify_menu_issues.py`）

- **成果物の保存**: 抽出候補（`*.candidate.json`）、エラー詳細（`*.error.json`）、全体サマリー（`summary.json`）を GitHub Actions の Artifact（`menu-extraction-reports`、保持期間 30 日）としてアップロードします。
- **Issue のライフサイクル管理**:
  - 各 Issue 本文に機械判読用のマーカーコメントを埋め込み、同じ期間・同じ原因の異常では新規 Issue や重複コメントを作成しません。
  - 異常内容が変わった場合は同一 Issue の本文を更新し、一度閉じた後に再発した場合は同じ Issue を再オープンします。
  - 正常に `ready` として公開された週に対応する未解決 Issue は自動でクローズします。
  - 運営者がプログラム改修や目視確認後に手動で Issue をクローズすると、`check-menu.yml` の `issues: [closed]` トリガーが起動し、即座に再検証・公開が実行されます。

---

## 5. CI テスト（`test-menu.yml`）

[.github/workflows/test-menu.yml](../.github/workflows/test-menu.yml) は `ryousyoku/**` や `tests/**` への Push / Pull Request で実行され、以下を検証します。

- `python -m unittest discover -s ryousyoku/scripts -p 'test_*.py' -v` による全ユニットテスト
- `ryousyoku/files/*.pdf` が存在する場合の `extract_menus.py --allow-held` 実行結果と公開 JSON の差分ゼロ確認
