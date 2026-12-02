# nitkc-ryousyoku

香川高等専門学校 詫間キャンパス 学生寮食堂の週間献立 PDF を取得・解析・検証し、Web サイトおよびアプリ向け JSON を配信する非公式プロジェクトのオープンソース版です。

- 本番サイト: https://ryousyoku.m4sak1.me/
- Android アプリ版: https://github.com/m4sa-k1/nitkc-ryousyoku-app

> **原本データの権利について**  
> 本リポジトリにはプログラムコード・スキーマ・仕様ドキュメント・Web UI のみを含めており、学校・給食業者が公開する献立 PDF や画像、およびそれらから抽出した献立データは同梱していません。

---

## 主な構成

- `ryousyoku/scripts/`
  - `check_and_process.py`: 公式 PDF の更新検知・期間抽出・画像化
  - `menu_extract.py`: PyMuPDF を用いた表構造・料理・栄養値の決定論的抽出と文字カバレッジ検証
  - `auto_publication.py`: 既知レイアウト照合・栄養合計検算・案内文混入防止による自動公開ゲート
  - `extract_menus.py`: 公開用 JSON（`data/parsed/*.json`）および `index.json` の生成
  - `notify_menu_issues.py`: 抽出失敗・保留時の GitHub Issue 通知
- `ryousyoku/`
  - `index.html`, `about.html`, `terms.html`, `css/`, `js/`, `sw.js`: 文字表示（アプリ版 UI 準拠）・画像表示・過去一覧を備えた PWA 対応 Web UI
  - `schemas/menu-v1.schema.json`: 献立 JSON スキーマ
- `docs/`
  - [menu-json-spec.md](docs/menu-json-spec.md)
  - [menu-json-implementation.md](docs/menu-json-implementation.md)
  - [menu-data-api.md](docs/menu-data-api.md)

---

## テストの実行

```bash
pip install -r ryousyoku/requirements.txt
python -m unittest discover -s ryousyoku/scripts -p 'test_*.py' -v
python ryousyoku/scripts/extract_menus.py --allow-held
```

---

## ライセンス

プログラムコードは [PolyForm Noncommercial License 1.0.0](LICENSE) の下で公開しています。  
商用利用はできません。詳細は [LICENSE](LICENSE) をご確認ください。
