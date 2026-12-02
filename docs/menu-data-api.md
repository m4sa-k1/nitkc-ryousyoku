# 寮食データ取得仕様（クライアント / アプリ向け）

最終更新: 2026-11-19

`https://ryousyoku.m4sak1.me/` が配信する、香川高専・詫間キャンパス学生寮の献立データ（文字形式のメニューおよび栄養データ）を外部アプリから取得・利用するための仕様書です。

---

## 1. 基本情報

- **ベースURL**: `https://ryousyoku.m4sak1.me/`
- **認証**: 不要（静的 JSON ファイルとして配信。HTTP `GET` のみ）
- **文字コード**: UTF-8（`application/json`）
- **日付・時刻**: 日付は `YYYY-MM-DD`、タイムゾーンは `Asia/Tokyo`
- **更新タイミング**: 毎日 0:00 JST に自動チェック・更新（休止期間や原本未更新時は変更なし）

---

## 2. エンドポイント一覧

### 構造化データ（文字メニュー・栄養データ）

| パス | 内容 |
| --- | --- |
| `GET /data/parsed/index.json` | 公開済み・保留中を含む全週の一覧と状態・原本 SHA-256・JSON ファイルパス |
| `GET /data/parsed/{path}` | 指定週の日別・食事別メニューおよび栄養データ（例: `/data/parsed/20261116-20261122.json`） |

### 参考：原本 PDF・画像・その他

| パス | 内容 |
| --- | --- |
| `GET /data/menus.json` | 原本 PDF・画像の一覧（`filename`, `period`, `downloaded_at`） |
| `GET /files/{filename}` | 原本 PDF（例: `/files/20261116-20261122.pdf`） |
| `GET /images/{basename}.png` | 献立表 PNG 画像（例: `/images/20261116-20261122.png`） |
| `GET /data/skip_periods.json` | 配信側の公式 PDF 取得休止期間（夏休み等） |

---

## 3. 推奨取得フロー

現在・過去を含むすべての文字メニューと栄養データを取得する手順です。

1. `GET https://ryousyoku.m4sak1.me/data/parsed/index.json` を取得する。
2. ルートの `schema_version === 1` を確認する。
3. `menus` 配列から **`status === "ready"` かつ `path` が存在するエントリのみ**を抽出する。
   - `status` が `ready` 以外の週（`pending_review`, `review_mismatch`, `unavailable`, `notice`）は構造化 JSON が公開されていないため取得しない。
4. 対象週（今週のみ、または全週）について `GET https://ryousyoku.m4sak1.me/data/parsed/${entry.path}` を取得する。
5. 取得した週別 JSON について以下を検証する：
   - `body.schema_version === 1`
   - `body.source.sha256 === entry.source_sha256`（キャッシュ利用時は原本差し替え検知に必須）
6. 日付指定・期間検索・全件統計を行いたい場合は、各週 JSON の `days` 配列を結合し、`date` 昇順（または降順）で扱う。

---

## 4. データ構造

### 4-1. `data/parsed/index.json`

```ts
interface ParsedMenuIndex {
  schema_version: 1;
  menus: ParsedMenuIndexEntry[];
}

interface ParsedMenuIndexEntry {
  filename: string;          // 例: "20261116-20261122.pdf"
  source_sha256: string;     // 元PDFのSHA-256（64桁小文字hex）
  parser_version: string;    // 例: "1"
  status: "ready" | "pending_review" | "review_mismatch" | "unavailable" | "notice";
  path?: string;             // status === "ready" のとき存在。例: "20261116-20261122.json"
  approval?: {               // 自動検証で公開された週などに付与される任意メタデータ
    method: string;
    layout_profile?: string;
  };
}
```

#### 実例（抜粋）

```json
{
  "schema_version": 1,
  "menus": [
    {
      "filename": "20261116-20261122.pdf",
      "source_sha256": "405ee3f808e751fa557f872977bf95baecd28fbf983ee274e56463ebfeb4adc7",
      "parser_version": "1",
      "status": "ready",
      "path": "20261116-20261122.json"
    },
    {
      "filename": "20261109-20261115.pdf",
      "source_sha256": "9d140c3292b215faf2c02dcf3d0ab63039105ba988d06131d97838921aa537e1",
      "parser_version": "1",
      "status": "ready",
      "approval": {
        "method": "automatic_checks",
        "layout_profile": "20261109-20261115"
      },
      "path": "20261109-20261115.json"
    }
  ]
}
```

---

### 4-2. 週別 JSON（`data/parsed/YYYYMMDD-YYYYMMDD.json`）

公式 JSON Schema は `ryousyoku/schemas/menu-v1.schema.json` に定義されています。

```ts
interface WeeklyMenu {
  schema_version: 1;
  source: {
    filename: string;        // 例: "20261116-20261122.pdf"
    sha256: string;          // 64桁小文字hex
    parser_version: string;  // 例: "1"
    method: "table_text" | "reviewed_transcription";
  };
  period: {
    start: string;           // "YYYY-MM-DD"
    end: string;             // "YYYY-MM-DD"
    timezone: "Asia/Tokyo";
  };
  document_type: "menu";
  notices: string[];         // 文書全体の注意書き（例: "※仕入れの都合により..."）
  days: DayMenu[];           // 日付昇順。1〜7日分（5日分など7日未満の週もある）
  warnings: Array<{
    code: "printed_total_mismatch";
    date: string;            // "YYYY-MM-DD"
    option: "A" | "B" | "standard";
  }>;
}

interface DayMenu {
  date: string;              // "YYYY-MM-DD"
  meals: {
    breakfast: Meal;
    lunch: Meal;
    dinner: Meal;
  };
  printed_daily_totals: Array<{
    id: "A" | "B" | "standard";
    nutrition: Nutrition;
  }>;
}

interface Meal {
  status: "listed" | "not_listed" | "not_served";
  common_items: string[];    // すべての選択肢に共通する料理（選択なし時は空配列）
  options: MealOption[];     // status === "listed" なら 1件("standard") または 2件("A", "B")。それ以外は空配列
  notes: string[];           // その食事に属するイベント・案内（例: "お菓子すくいイベント"）
}

interface MealOption {
  id: "A" | "B" | "standard";
  items: string[];           // この選択肢固有の料理（standard の場合は全料理）
  nutrition: Nutrition;      // この選択肢 + common_items を含めた1食全体の栄養値
}

interface Nutrition {
  energy_kcal: number | null; // エネルギー (kcal) >= 0
  protein_g: number | null;   // 蛋白質 (g) >= 0（小数1桁精度）
  fat_g: number | null;       // 脂質 (g) >= 0（小数1桁精度）
  salt_g: number | null;      // 食塩相当量 (g) >= 0（小数1桁精度）
}
```

#### 実例（選択式 `A`/`B`、固定 `standard`、記載なし `not_listed` の3パターン）

```json
{
  "date": "2026-11-16",
  "meals": {
    "breakfast": {
      "status": "listed",
      "common_items": [
        "切干大根の炒め煮",
        "魚フライ",
        "野菜サラダ",
        "味噌汁",
        "牛乳（200ml）"
      ],
      "options": [
        {
          "id": "A",
          "items": ["ごはん"],
          "nutrition": {
            "energy_kcal": 948,
            "protein_g": 26.4,
            "fat_g": 25.7,
            "salt_g": 2.7
          }
        },
        {
          "id": "B",
          "items": ["パン", "ジャム・マーガリン"],
          "nutrition": {
            "energy_kcal": 791,
            "protein_g": 27.4,
            "fat_g": 35.8,
            "salt_g": 4.2
          }
        }
      ],
      "notes": []
    },
    "lunch": {
      "status": "listed",
      "common_items": [],
      "options": [
        {
          "id": "standard",
          "items": [
            "山菜おろしそば",
            "鮭ごはん",
            "白菜のゆず和え",
            "チョコケーキ"
          ],
          "nutrition": {
            "energy_kcal": 814,
            "protein_g": 25.8,
            "fat_g": 8.4,
            "salt_g": 5.7
          }
        }
      ],
      "notes": []
    },
    "dinner": {
      "status": "not_listed",
      "common_items": [],
      "options": [],
      "notes": []
    }
  },
  "printed_daily_totals": [
    {
      "id": "A",
      "nutrition": {
        "energy_kcal": 2692,
        "protein_g": 92.0,
        "fat_g": 58.1,
        "salt_g": 10.9
      }
    }
  ]
}
```

---

## 5. クライアント実装時の重要な注意点

1. **料理一覧の組み立て方**
   - `options` が `A` / `B` の場合、1食の料理全体は **`option.items` ＋ `meal.common_items`** です。
   - `options` が `standard` の場合、`common_items` は空配列で、`option.items` に全料理が入ります。
2. **栄養値の二重計上を避ける**
   - `option.nutrition` は**すでに `option.items` と `common_items` を合算した1食全体の値**です。共通料理分の栄養を別途足さないでください。
3. **`null` と `0` を区別する**
   - `nutrition` の各項目が `null` の場合は「記載なし・不明」を意味します。勝手に `0` に変換せず、欠落・不完全として扱ってください。
4. **`not_listed` / `not_served` の扱い**
   - 原本が空欄の食事は `status: "not_listed"`、`options: []`、`common_items: []` です（例: 2026-09-30 朝・昼）。架空の 0 kcal メニューを生成しないでください。
5. **朝・昼・夕の A/B 選択は独立している**
   - 朝食だけでなく、日によっては夕食にも A/B 選択肢があります。「朝 A を選んだら夕も A」とは限りません。
6. **`printed_daily_totals` の扱い**
   - `printed_daily_totals` は PDF 最下段に印字された1日合計（参考値）です。朝 A・夕 B のような組み合わせの合計を計算する場合は、各食の `options[].nutrition` を足し上げてください（浮動小数点誤差を避けるため、10倍整数または Decimal 計算を推奨）。
7. **週の長さ・月またぎ**
   - 基本は月曜〜日曜の7日間ですが、5日間の週（例: `20260930-20261004.json`）や月・年またぎの週も存在します。曜日や日数を固定前提にしないでください。
8. **原本差し替え（改訂）とキャッシュ**
   - 同じ期間の PDF が後から差し替わることがあり、その場合 `source.sha256` が変わります。
   - ローカルキャッシュや個人記録（A/B選択・欠食など）は `source.sha256` と紐付けて管理し、ハッシュが変わった場合は旧キャッシュを破棄してください。
9. **前方互換性**
   - JSON に未知のフィールドが追加されてもエラーにせず無視する実装にしてください。一方、`schema_version` が非対応の値（`1` 以外）の場合はパースを中断してください。

---

## 6. 最小取得サンプル（TypeScript / JavaScript）

```ts
const BASE_URL = "https://ryousyoku.m4sak1.me/data/parsed";

export async function fetchAllReadyMenus() {
  const indexRes = await fetch(`${BASE_URL}/index.json`);
  if (!indexRes.ok) throw new Error(`Failed to fetch index: ${indexRes.status}`);
  const index = await indexRes.json();
  if (index.schema_version !== 1) throw new Error("Unsupported schema_version");

  const readyEntries = index.menus.filter(
    (entry: any) => entry.status === "ready" && typeof entry.path === "string"
  );

  const weeks = await Promise.all(
    readyEntries.map(async (entry: any) => {
      const res = await fetch(`${BASE_URL}/${entry.path}`);
      if (!res.ok) throw new Error(`Failed to fetch ${entry.path}: ${res.status}`);
      const week = await res.json();
      if (week.schema_version !== 1 || week.source?.sha256 !== entry.source_sha256) {
        throw new Error(`Integrity mismatch for ${entry.path}`);
      }
      return week;
    })
  );

  // 全期間の日別データを日付昇順でフラット化
  const days = weeks
    .flatMap((week) =>
      week.days.map((day: any) => ({
        ...day,
        source: week.source,
        notices: week.notices,
      }))
    )
    .sort((a, b) => a.date.localeCompare(b.date));

  return { weeks, days };
}
```
