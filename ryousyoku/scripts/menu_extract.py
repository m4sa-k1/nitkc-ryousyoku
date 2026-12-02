"""Deterministic menu extraction. Validation is not proof of semantic correctness.

Publication additionally requires a reviewed result or known-layout checks (see extract_menus).
"""
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal
import hashlib
import json
from itertools import product
from pathlib import Path
import re
import unicodedata

import fitz
from jsonschema import Draft202012Validator, FormatChecker

from check_and_process import REVIEWED_PERIODS, extract_period_from_text

PARSER_VERSION = "1"
MEALS = ("breakfast", "lunch", "dinner")
NUTRIENTS = ("energy_kcal", "protein_g", "fat_g", "salt_g")
SIDEBAR = ("朝食", "昼食", "夕食")
SCHEMA_PATH = Path(__file__).resolve().parents[1] / "schemas/menu-v1.schema.json"


class ExtractionError(ValueError):
    def __init__(self, code, detail):
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}")


def require(condition, code, detail):
    if not condition:
        raise ExtractionError(code, detail)


def validate_result(result):
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    errors = sorted(validator.iter_errors(result), key=lambda error: str(error.path))
    require(not errors, "json_schema", str(errors[0]) if errors else "")
    start, end = [datetime.strptime(result["period"][key], "%Y-%m-%d").date()
                  for key in ("start", "end")]
    require(0 <= (end - start).days <= 6, "json_period", str(result["period"]))
    require(result["source"]["filename"] == f"{start:%Y%m%d}-{end:%Y%m%d}.pdf",
            "json_filename", result["source"]["filename"])
    expected = [(start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]
    require([day["date"] for day in result["days"]] == expected, "json_days", str(expected))
    for day in result["days"]:
        for meal in day["meals"].values():
            ids = [option["id"] for option in meal["options"]]
            require(ids in ([], ["standard"], ["A", "B"]), "json_options", str(ids))
            require(not meal["common_items"] or ids == ["A", "B"], "json_common", str(ids))
        ids = [total["id"] for total in day["printed_daily_totals"]]
        require(ids in (["standard"], ["A", "B"]), "json_totals", str(ids))
    return result


def compact(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or ""))


def lines(text):
    return [line.strip() for line in (text or "").splitlines() if line.strip()]


def nutrition(text):
    """Consume the entire cell; unmatched suffixes/labels/units are errors."""
    text = compact(text)
    require(bool(text), "missing_nutrition", "栄養欄が空です")
    chunks = re.split(r"\[([AB])\]", text)
    if len(chunks) == 1:
        sections = [("standard", text)]
    else:
        require(chunks[0] == "" and chunks[1::2] == ["A", "B"],
                "nutrition_options", text)
        sections = list(zip(chunks[1::2], chunks[2::2]))
    pattern = (r"エネルギー(\d+)kcal蛋白質(\d+(?:\.\d)?)g"
               r"脂質(\d+(?:\.\d)?)g食塩(\d+(?:\.\d)?)g")
    result = {}
    for label, section in sections:
        match = re.fullmatch(pattern, section)
        require(match is not None, "nutrition_syntax", section)
        values = match.groups()
        result[label] = dict(zip(NUTRIENTS, [int(values[0]), *map(float, values[1:])]))
    return result


def parse_meal(menu_text, nutrition_text):
    items = lines(menu_text)
    if not items:
        require(not compact(nutrition_text), "orphan_nutrition", nutrition_text)
        return {"status": "not_listed", "common_items": [], "options": [], "notes": []}
    notes = []
    if "お菓子すくい" in items:
        index = items.index("お菓子すくい")
        require(items[index:] == ["お菓子すくい", "イベント"], "unknown_note", menu_text)
        notes.append("お菓子すくいイベント")
        items = items[:index]
    markers = [compact(item) for item in items if compact(item).startswith("[")]
    if markers:
        require(markers == ["[A]", "[B]", "[共通料理]"], "menu_options", menu_text)
        require(compact(items[0]) == "[A]", "items_before_options", menu_text)
        groups = {"A": [], "B": [], "common": []}
        current = None
        for item in items:
            normalized = compact(item)
            if normalized in ("[A]", "[B]", "[共通料理]"):
                current = {"[A]": "A", "[B]": "B", "[共通料理]": "common"}[normalized]
            else:
                groups[current].append(item)
        require(all(groups.values()), "empty_option", menu_text)
        option_items = {"A": groups["A"], "B": groups["B"]}
        common_items = groups["common"]
    else:
        option_items = {"standard": items}
        common_items = []
    for item in common_items + [x for group in option_items.values() for x in group]:
        require(not re.search(r"[\[\]【】\ufffd]|イベント|お知らせ|kcal|蛋白質|食塩", item),
                "unknown_menu_text", item)
    values = nutrition(nutrition_text)
    require(set(values) == set(option_items), "option_mismatch", menu_text)
    return {
        "status": "listed", "common_items": common_items,
        "options": [{"id": label, "items": group, "nutrition": values[label]}
                    for label, group in option_items.items()],
        "notes": notes,
    }


def char_center(char):
    box = char["bbox"]
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def contains(box, char):
    x, y = char_center(char)
    return box[0] <= x < box[2] and box[1] <= y < box[3]


def page_chars(page):
    return [char for block in page.get_text("rawdict")["blocks"]
            for line in block.get("lines", []) for span in line["spans"]
            for char in span["chars"] if not char["c"].isspace()]


def cell_text(box, chars, y_tolerance=3.5):
    """Order cell characters by vertical line center, then left-to-right.

    PyMuPDF's table.extract() splits lines by top y0, which can push smaller-font
    numbers onto a separate line below their labels (e.g. '脂質 g 食塩 g\\n77.4 12.1').
    """
    cell_chars = [char for char in chars if contains(box, char)]
    if not cell_chars:
        return ""
    cell_chars.sort(key=lambda char: char_center(char)[1])
    grouped = []
    for char in cell_chars:
        cy = char_center(char)[1]
        if not grouped or abs(cy - grouped[-1][0]) > y_tolerance:
            grouped.append([cy, [char]])
        else:
            row_chars = grouped[-1][1]
            row_chars.append(char)
            grouped[-1][0] = sum(char_center(item)[1] for item in row_chars) / len(row_chars)
    return "\n".join(
        "".join(char["c"] for char in sorted(row_chars, key=lambda item: char_center(item)[0]))
        for _, row_chars in grouped
    )


def verify_text_coverage(table, cells, chars):
    """Independent character accounting catches dropped/duplicated/cross-column text."""
    boxes = [box for row in table.rows for box in row.cells if box is not None]
    for char in chars:
        if contains(table.bbox, char):
            require(sum(contains(box, char) for box in boxes) == 1,
                    "character_assignment", f"text={char['c']!r}, bbox={char['bbox']}")
    for ri, row in enumerate(table.rows):
        for ci, box in enumerate(row.cells):
            if box is None:
                continue  # Merged sidebar is accounted by its enclosing cell.
            raw = "".join(char["c"] for char in chars if contains(box, char))
            require(Counter(compact(raw)) == Counter(compact(cells[ri][ci])),
                    "cell_coverage", f"row={ri}, column={ci}")


def outside_text(page, table):
    chunks = []
    for block in page.get_text("rawdict")["blocks"]:
        for line in block.get("lines", []):
            text = "".join(char["c"] for span in line["spans"] for char in span["chars"]
                           if not contains(table.bbox, char))
            if compact(text):
                chunks.append(text.strip())
    return chunks


def check_outside(chunks, period_filename):
    notes = []
    names = {"香川高専詫間キャンパス学生寮食堂", "香川高専詫間キャンパス学生寮", "週間献立表", "週間献立"}
    footer_re = re.compile(r"^※仕入れの都合により献立が変更になる(?:場合|こと)があります。?$")
    # Some PDFs draw the title one character at a time, others in a single line.
    remaining = []
    for chunk in chunks:
        value = compact(chunk)
        if footer_re.match(value):
            notes.append(chunk)
        else:
            remaining.append(chunk)
    text = "".join(remaining)
    # Date extraction may use multiple lines, so handle its complete string first.
    extracted = extract_period_from_text(text)
    require(extracted is not None and extracted[0] == period_filename,
            "header_period", text)
    normalized = compact(text)
    date_pattern = (r"(?:期間:|年月日:)(?:\d{4}/\d{1,2}/\d{1,2}|\d{4}年\d{1,2}月\d{1,2}日)"
                    r"(?:\([月火水木金土日]\))?[~〜]"
                    r"(?:\d{4}/\d{1,2}/\d{1,2}|\d{4}年\d{1,2}月\d{1,2}日)"
                    r"(?:\([月火水木金土日]\))?")
    normalized, count = re.subn(date_pattern, "", normalized)
    require(count == 1, "header_date_syntax", text)
    for name in sorted(names, key=len, reverse=True):
        normalized = normalized.replace(name, "")
    require(normalized == "", "unclassified_outside_text", normalized)
    return notes


def total_warnings(day):
    """Keep original totals even when the publisher's arithmetic is inconsistent."""
    warnings = []
    choices = [meal["options"] for meal in day["meals"].values() if meal["options"]]
    for printed in day["printed_daily_totals"]:
        label = printed["id"]
        preferred = [[option for option in options if option["id"] in (label, "standard")]
                     for options in choices]
        combinations = list(product(*preferred)) if all(preferred) else []
        matches = False
        for combination in combinations:
            matches = all(abs(sum(Decimal(str(option["nutrition"][key])) for option in combination)
                              - Decimal(str(printed["nutrition"][key])))
                          <= (Decimal(2) if key == "energy_kcal" else Decimal("0.2"))
                          for key in NUTRIENTS)
            if matches:
                break
        if not matches:
            warnings.append({"code": "printed_total_mismatch", "date": day["date"], "option": label})
    return warnings


def extract_menu(pdf_bytes):
    digest = hashlib.sha256(pdf_bytes).hexdigest()
    # Exact, visually reviewed transcriptions for originals without usable text.
    # Never reuse it for a similar document or merely matching dates.
    override_dir = Path(__file__).with_name("reviewed_overrides")
    for override_path in sorted(override_dir.glob("*.json")):
        override = json.loads(override_path.read_text(encoding="utf-8"))
        if override["source"]["sha256"] == digest:
            require(override["source"]["parser_version"] == PARSER_VERSION,
                    "override_version", str(override_path))
            return validate_result(override)
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        require(len(doc) == 1, "page_count", f"pages={len(doc)}")
        page = doc[0]
        require(digest not in json.loads(REVIEWED_PERIODS.read_text(encoding="utf-8")),
                "scanned_menu", "期間のみ照合済みです。献立と栄養の文字層は利用できません")
        text = page.get_text()
        require(bool(text.strip()), "no_text", "テキスト層がありません")
        require("\ufffd" not in text, "invalid_text", "文字化けがあります")
        try:
            period = extract_period_from_text(text)
        except ValueError as error:
            raise ExtractionError("period", str(error)) from error
        require(period is not None, "period", "期間を認識できません")
        filename = period[0]
        start, end = [datetime.strptime(value, "%Y%m%d").date()
                      for value in filename[:-4].split("-")]
        result = {
            "schema_version": 1,
            "source": {"filename": filename, "sha256": digest, "parser_version": PARSER_VERSION,
                       "method": "table_text"},
            "period": {"start": start.isoformat(), "end": end.isoformat(), "timezone": "Asia/Tokyo"},
            "document_type": "menu", "notices": [], "days": [], "warnings": [],
        }
        tables = page.find_tables().tables
        require(len(tables) == 1, "table_count", f"tables={len(tables)}")
        table = tables[0]
        cells = table.extract()
        count = (end - start).days + 1
        require(table.col_count == count + 1 and table.row_count in (9, 10),
                "table_shape", f"rows={table.row_count}, columns={table.col_count}, days={count}")
        for index, label in enumerate(SIDEBAR):
            require(compact(cells[2 + index * 2][0]) == label, "meal_label", label)
        require(all(not compact(cells[ri][0]) for ri in (0, 1, 3, 5, 7, 8)),
                "sidebar_text", "未知の見出し")
        if len(cells) == 10:
            require(all(not compact(value) for value in cells[9]), "extra_row", str(cells[9]))
        chars = page_chars(page)
        verify_text_coverage(table, cells, chars)
        result["notices"] = check_outside(outside_text(page, table), filename)
        for column in range(1, count + 1):
            day_date = start + timedelta(days=column - 1)
            require(compact(cells[0][column]) == "月火水木金土日"[day_date.weekday()]
                    and compact(cells[1][column]) == str(day_date.day),
                    "column_date", f"column={column}, expected={day_date}")
            day = {"date": day_date.isoformat(), "meals": {}, "printed_daily_totals": []}
            for index, key in enumerate(MEALS):
                try:
                    nutrition_text = cell_text(table.rows[3 + 2 * index].cells[column], chars)
                    day["meals"][key] = parse_meal(cells[2 + 2 * index][column], nutrition_text)
                except ExtractionError as error:
                    raise ExtractionError(error.code, f"{day_date} {key}: {error.detail}") from error
            day["printed_daily_totals"] = [{"id": label, "nutrition": value}
                                           for label, value in nutrition(cell_text(table.rows[8].cells[column], chars)).items()]
            result["warnings"].extend(total_warnings(day))
            result["days"].append(day)
        return validate_result(result)
