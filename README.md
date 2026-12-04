# 寮食献立（Nitkc Ryousyoku）

香川高等専門学校・詫間キャンパスの学生寮の献立を確認しやすくする非公式サービス「寮食献立」の、PDF 取得・解析・検証パイプラインと Web 版 UI を収録したリポジトリです。

- [Web 版（本番サイト）](https://ryousyoku.m4sak1.me/)：文字表示・画像表示の切り替え、過去一覧、PDF 閲覧
- [Android アプリ版（nitkc-ryousyoku-app）](https://github.com/m4sa-k1/nitkc-ryousyoku-app)：日別文字表示、栄養レポート、献立統計、通知、ウィジェット
- [利用規約](https://ryousyoku.m4sak1.me/terms.html) / [しくみ](https://ryousyoku.m4sak1.me/about.html)
- 運営者：[m4sak1.me](https://m4sak1.me/) / お問い合わせ：<sup@m4sak1.me>

学校・給食業者が提供する公式サービスではありません。献立の変更やアレルギー等については原本・掲示でも確認してください。原本に由来する献立内容・画像・PDF の権利は、学校・給食業者等の権利者に帰属します。本リポジトリにはプログラムコード・スキーマ・仕様ドキュメント・Web UI のみを収録しており、学校が公開する実 PDF・画像・抽出済み献立データは同梱していません。

最終更新：2026年12月3日

## 主な機能

| 分類 | 機能 | 内容 |
| --- | --- | --- |
| Web 版 UI | 文字表示 | アプリ版 UI 準拠の 7 日間セレクタで朝・昼・夕、A/B、共通料理、特記事項を表示 |
| Web 版 UI | 画像・PDF 表示 | 文字表示とワンタップで切り替え。画像拡大モーダルと原本 PDF ダウンロードに対応 |
| Web 版 UI | 過去の献立一覧 | バックナンバーを一覧表示し、選択した週を文字・画像どちらでも閲覧可能 |
| Web 版 UI | PWA / オフライン | Service Worker（`sw.js`）により JSON はネットワーク優先、画像・PDF はキャッシュ優先で配信 |
| 自動取得 | PDF 監視・画像化 | 公式 PDF を日次取得し、SHA-256 で差分検知。期間を読み取り 150 DPI の PNG へ変換 |
| 解析・検証 | 決定論的抽出 | PyMuPDF の文字単位座標から表構造・料理・栄養値を抽出し、文字の欠落・重複を検証 |
| 自動公開 | 多段階安全ゲート | 既知書式プロファイル・許可フォント・栄養合計一致・案内文混入チェックを通過した週のみ公開 |
| 運用補助 | Issue 自動通知 | 確認待ちや抽出失敗を GitHub Issue で通知し、正常公開を確認すると自動でクローズ |

## システム全体の構成

```mermaid
flowchart TD
    PDF[学校が公開する献立PDF] --> GET[GitHub Actions: check-menu.yml]
    GET --> ARCHIVE[期間認識・PDF保存・PNG画像化]
    ARCHIVE --> EXTRACT[表・文字座標から料理と栄養を抽出]
    EXTRACT --> CHECK{原本照合済み、または既知書式の安全ゲート通過}
    CHECK -->|成功| JSON[献立JSONを公開: data/parsed/]
    CHECK -->|保留・失敗| ISSUE[運営者向けIssue通知・診断成果物保存]
    ARCHIVE --> WEB[Web版: 画像・PDF・文字表示]
    JSON --> WEB
    ARCHIVE --> APP[Androidアプリ: nitkc-ryousyoku-app]
    JSON --> APP
```

本リポジトリは上記パイプラインのソースコードと Web UI を公開するものです。本番データの取得・アーカイブ・配信（`ryousyoku/files/*.pdf`, `ryousyoku/images/*.png`, `ryousyoku/data/`）は本番運用用リポジトリで行っています。

### 1. PDF の取得・期間認識・画像化

`ryousyoku/scripts/check_and_process.py` が担当します。

1. GitHub Actions（[check-menu.yml](.github/workflows/check-menu.yml)）で毎日 0:00（日本時間、UTC 15:00）に更新処理を実行します。手動実行や取得休止期間の設定にも対応しています。
2. 公式 PDF を取得し、SHA-256 で前回の内容と比較します。
3. 内容が変わった場合、PDF 本文から開始日・終了日を読み取ります（スラッシュ形式・年月日曜日付き形式に対応）。期間を確定できなければ取得日・現在日で補完せず更新を止めます。
4. `YYYYMMDD-YYYYMMDD.pdf` として保存し、先頭ページを PyMuPDF で 150 DPI の PNG へ変換して `data/menus.json` を更新します。

### 2. 表・文字座標からの抽出と検証

`ryousyoku/scripts/menu_extract.py` が担当します。AI による推測や補完は行わず、決定論的な抽出と厳密な照合を行います。

- **文字カバレッジ検証（`verify_text_coverage`）**: 表内の全文字がちょうど 1 つのセルに割り当てられていること、セル内の文字種別カウントが抽出結果と一致することを検証し、文字の欠落・重複・列またぎを検知します。
- **表外テキスト検証（`check_outside`）**: 施設名・表題・対象期間・定型フッター注記（「※仕入れの都合により献立が変更になる場合／ことがあります。」等）以外の未知のテキストが表外にある場合は `unclassified_outside_text` として保留します。
- **スキーマ検証（`validate_result`）**: 出力 JSON を [menu-v1.schema.json](ryousyoku/schemas/menu-v1.schema.json) に照合し、日付の連続性・必須項目・栄養値の妥当性を確認します。

### 3. 自動公開の安全ゲート

`ryousyoku/scripts/auto_publication.py` と `ryousyoku/scripts/extract_menus.py` が担当します。構造抽出に成功しても、以下のすべてを満たさない限り公開用 JSON（`data/parsed/*.json`）は生成しません。

1. **原本由来の文字抽出であること**: テキスト層のない PDF 等は自動公開せず、目視確認済みデータ（`reviewed_overrides` / `tests/fixtures/menu_expected/manifest.json`）のみ許可します。
2. **既知レイアウトとの一致**: `known_menu_layouts.json` に対し、まず厳密一致（許容誤差 1.5%・フォント完全一致）で照合し、新規の週でも「同一ページサイズ・同一セル結合パターン・許可フォント集合（`ALLOWED_FONTS`）の部分集合・列幅/行高の許容範囲内（±8%）」を満たす場合のみ自動公開を許可します。
3. **栄養合計の一致**: 原本記載の 1 日合計（`printed_daily_totals`）と各食の組み合わせ合計が一致しない週は `printed_total_mismatch` として保留します。
4. **案内文の誤認防止**: 料理欄に「お知らせ」「休業」「変更」等の案内表現（`NOTICE`）が含まれる場合は `suspected_notice` として保留します。

### 4. 異常通知と Issue 連携

`ryousyoku/scripts/notify_menu_issues.py` が担当します。

- 確認待ちや抽出失敗が発生した週について、診断レポートを GitHub Actions の成果物（30 日保持）として保存し、対象期間・理由・診断コードを GitHub Issue で通知します。
- 同じ異常では重複して Issue やコメントを増やさず、正常な公開を確認できた時点で自動的に Issue をクローズします。再発時は同じ Issue を再開します。

### 5. Web 版 UI と PWA

`ryousyoku/` 配下の静的ファイルで構成されています。

- **デザイン・タイポグラフィ**: 暖色系パレット（`#FFF8F0` / `#FF8C42`）と **LINE Seed JP** を中心とした読みやすい UI を採用しています。
- **表示切り替え**: `index.html` / `js/main.js` で「文字」と「画像」を切り替えられます（選択は `localStorage` に保持）。文字データが未準備の週は「画像で確認する」ボタンを表示します。
- **オフライン・キャッシュ戦略（`sw.js`）**: `menus.json` および `data/parsed/*.json` は Network-First、画像・PDF は Cache-First、静的アセットは Stale-While-Revalidate で配信します。

## リポジトリ構成

```text
.
├── .github/workflows/
│   ├── check-menu.yml              # 定期取得・抽出・Issue通知ワークフロー
│   └── test-menu.yml               # ユニットテスト・整合性チェックワークフロー
├── docs/
│   ├── menu-data-api.md            # 配信API仕様
│   ├── menu-json-implementation.md # JSON抽出実装メモ
│   └── menu-json-spec.md           # JSONデータ仕様
├── ryousyoku/
│   ├── index.html                  # メインページ（文字・画像表示、過去一覧）
│   ├── about.html                  # このサイトのしくみ
│   ├── terms.html                  # 利用規約・お問い合わせ
│   ├── css/style.css               # スタイルシート
│   ├── js/main.js                  # フロントエンド制御
│   ├── sw.js                       # Service Worker
│   ├── manifest.json               # PWA マニフェスト
│   ├── robots.txt / sitemap.xml    # クローラー向け設定
│   ├── requirements.txt            # Python 依存パッケージ
│   ├── schemas/menu-v1.schema.json # 献立 JSON スキーマ
│   └── scripts/                    # 取得・抽出・検証・通知スクリプトとテスト
├── tests/fixtures/menu_expected/   # 目視確認済み参照マニフェスト（雛形）
├── CODE_OF_CONDUCT.md              # 行動規範
├── LICENSE                         # PolyForm Noncommercial License 1.0.0
└── README.md
```

## 開発・テスト

Python 3.12 以降を前提としています。公開リポジトリでは原本 PDF に依存しない合成テストを実行できます。

```sh
pip install -r ryousyoku/requirements.txt
python -m unittest discover -s ryousyoku/scripts -p 'test_*.py' -v
```

`ryousyoku/files/` に PDF を配置して抽出処理を試す場合は、以下を実行します。

```sh
python ryousyoku/scripts/extract_menus.py --allow-held
```

解析・検証・公開ワークフローの詳細は [docs/parsing-workflow.md](docs/parsing-workflow.md)、データ仕様の詳細は [docs/menu-json-spec.md](docs/menu-json-spec.md) および [docs/menu-data-api.md](docs/menu-data-api.md) を参照してください。

## ライセンスと行動規範

本リポジトリのプログラムコード・Web UI・ドキュメントは [PolyForm Noncommercial License 1.0.0](LICENSE) の下で公開しています。商用利用はできません。許可される利用目的や再配布時の条件は [LICENSE](LICENSE) を確認してください。なお、原本に由来する献立データの権利とは別に扱います。

参加にあたっては [行動規範（CODE_OF_CONDUCT.md）](CODE_OF_CONDUCT.md) を確認してください。
