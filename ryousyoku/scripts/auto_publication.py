"""Allow new text PDFs only after structural extraction and known-layout checks.

This is deterministic validation, not AI or proof of semantic correctness.
Reviewed historical transcriptions remain tied to their exact PDF hashes.
"""
import hashlib
import json
from pathlib import Path
import re

import fitz
from menu_extract import ExtractionError, compact, require, total_warnings, validate_result

PROFILES = Path(__file__).with_name("known_menu_layouts.json")
GEOMETRY_TOLERANCE = 0.015  # Page fraction; about 9pt vertically on landscape A4.
STRUCTURAL_GEOMETRY_TOLERANCE = 0.08  # Allows Excel column/row auto-fit shifts across weeks.
ALLOWED_FONTS = frozenset({"HGMaruGothicMPRO", "MS-Gothic", "MS-PGothic", "BIZ-UDPGothic", "BIZ-UDGothic"})
NOTICE = re.compile(r"イベント|お知らせ|ご案内|休業|休止|欠食届|提出|締切|締め切り|配布|いたします|ください|変更")


def layout_signature(page, table):
    width, height = page.rect.width, page.rect.height
    def normalized(box):
        return None if box is None else [round(value / (width if i % 2 == 0 else height), 6) for i, value in enumerate(box)]
    fonts = sorted({re.sub(r"^[A-Z]{6}\+", "", span["font"])
                    for block in page.get_text("dict")["blocks"] for line in block.get("lines", []) for span in line["spans"]})
    return {"page_size": [round(width, 3), round(height, 3)], "fonts": fonts,
            "cells": [[normalized(box) for box in row.cells] for row in table.rows]}


def _fonts_compatible(actual_fonts, expected_fonts):
    if not actual_fonts:
        return False
    if actual_fonts == expected_fonts:
        return True
    return set(actual_fonts).issubset(ALLOWED_FONTS) and set(expected_fonts).issubset(ALLOWED_FONTS)


def matches_layout(actual, expected, tolerance=GEOMETRY_TOLERANCE, allow_font_subset=False):
    fonts_ok = _fonts_compatible(actual["fonts"], expected["fonts"]) if allow_font_subset else actual["fonts"] == expected["fonts"]
    if not fonts_ok or any(abs(a - b) > 1 for a, b in zip(actual["page_size"], expected["page_size"])):
        return False
    if len(actual["cells"]) != len(expected["cells"]):
        return False
    for row, known in zip(actual["cells"], expected["cells"]):
        if len(row) != len(known):
            return False
        for box, known_box in zip(row, known):
            if (box is None) != (known_box is None):
                return False
            if box is not None:
                if box[2] <= box[0] or box[3] <= box[1]:
                    return False
                if any(abs(a - b) > tolerance for a, b in zip(box, known_box)):
                    return False
    return True


def validate_automatic(pdf_bytes, result):
    validate_result(result)
    require(result["source"]["method"] == "table_text", "manual_transcription", "文字抽出以外の新しい原本は照合が必要です")
    require(hashlib.sha256(pdf_bytes).hexdigest() == result["source"]["sha256"], "source_hash", "原本と結果のハッシュが異なります")
    require(not result["warnings"] and not any(total_warnings(day) for day in result["days"]),
            "printed_total_mismatch", "原本の1日合計と各食の集計を照合できません")
    for day in result["days"]:
        for meal in day["meals"].values():
            items = meal["common_items"] + [item for option in meal["options"] for item in option["items"]]
            require(not any(NOTICE.search(compact(item)) for item in items), "suspected_notice", "料理欄に案内と思われる表現があります")
    with fitz.open(stream=pdf_bytes, filetype="pdf") as document:
        require(len(document) == 1, "page_count", "複数ページの原本です")
        page = document[0]
        require(sum(len(drawing["items"]) for drawing in page.get_drawings()) <= 64,
                "unknown_graphics", "文字が図形化された原本など、未対応の描画構成です")
        tables = page.find_tables().tables
        require(len(tables) == 1, "table_count", "表の数が異なります")
        actual = layout_signature(page, tables[0])
    profiles = json.loads(PROFILES.read_text(encoding="utf-8"))
    require(profiles.get("schema_version") == 1, "layout_profiles", "書式プロファイルが未対応です")
    for tolerance, allow_subset in ((GEOMETRY_TOLERANCE, False), (STRUCTURAL_GEOMETRY_TOLERANCE, True)):
        for profile in profiles["profiles"]:
            if matches_layout(actual, profile, tolerance=tolerance, allow_font_subset=allow_subset):
                return profile["id"]
    raise ExtractionError("unknown_layout", "表の配置・セル結合・フォントが対応済みの書式と一致しません")
