from copy import deepcopy
import json
from pathlib import Path
import unittest

from auto_publication import PROFILES, STRUCTURAL_GEOMETRY_TOLERANCE, matches_layout
from menu_extract import ExtractionError, check_outside, total_warnings, validate_result


ROOT = Path(__file__).resolve().parents[2]


def sample_menu_json():
    return {
        "schema_version": 1,
        "source": {
            "filename": "20261130-20261206.pdf",
            "sha256": "0" * 64,
            "parser_version": "1",
            "method": "table_text",
        },
        "period": {
            "start": "2026-11-30",
            "end": "2026-12-06",
            "timezone": "Asia/Tokyo",
        },
        "document_type": "menu",
        "notices": ["※仕入れの都合により献立が変更になる場合があります"],
        "days": [
            {
                "date": f"2026-12-{day:02d}" if day <= 6 else "2026-11-30",
                "meals": {
                    "breakfast": {
                        "status": "listed",
                        "common_items": ["味噌汁", "野菜サラダ"],
                        "options": [
                            {
                                "id": "A",
                                "items": ["ごはん"],
                                "nutrition": {"energy_kcal": 500, "protein_g": 20.0, "fat_g": 10.0, "salt_g": 2.0},
                            },
                            {
                                "id": "B",
                                "items": ["パン"],
                                "nutrition": {"energy_kcal": 450, "protein_g": 18.0, "fat_g": 15.0, "salt_g": 2.5},
                            },
                        ],
                        "notes": [],
                    },
                    "lunch": {
                        "status": "listed",
                        "common_items": [],
                        "options": [
                            {
                                "id": "standard",
                                "items": ["カレーライス"],
                                "nutrition": {"energy_kcal": 700, "protein_g": 25.0, "fat_g": 20.0, "salt_g": 3.0},
                            }
                        ],
                        "notes": [],
                    },
                    "dinner": {
                        "status": "listed",
                        "common_items": [],
                        "options": [
                            {
                                "id": "standard",
                                "items": ["焼き魚", "ごはん"],
                                "nutrition": {"energy_kcal": 650, "protein_g": 30.0, "fat_g": 15.0, "salt_g": 2.5},
                            }
                        ],
                        "notes": [],
                    },
                },
                "printed_daily_totals": [
                    {"id": "A", "nutrition": {"energy_kcal": 1850, "protein_g": 75.0, "fat_g": 45.0, "salt_g": 7.5}},
                    {"id": "B", "nutrition": {"energy_kcal": 1800, "protein_g": 73.0, "fat_g": 50.0, "salt_g": 8.0}},
                ],
            }
            for day in (30, 1, 2, 3, 4, 5, 6)
        ],
        "warnings": [],
    }


class SyntheticMenuTests(unittest.TestCase):
    def test_footer_variants_and_outside_text_rejection(self):
        for footer in (
            "※仕入れの都合により献立が変更になる場合があります。",
            "※仕入れの都合により献立が変更になる場合があります",
            "※仕入れの都合により献立が変更になることがあります。",
            "※仕入れの都合により献立が変更になることがあります",
        ):
            notes = check_outside(
                ["香川高専詫間キャンパス学生寮食堂", "週間献立表", "期間:2026/11/30~2026/12/6", footer],
                "20261130-20261206.pdf",
            )
            self.assertEqual(notes, [footer])

        with self.assertRaises(ExtractionError) as error:
            check_outside(
                ["香川高専詫間キャンパス学生寮食堂", "週間献立表", "期間:2026/11/30~2026/12/6", "UNEXPECTED"],
                "20261130-20261206.pdf",
            )
        self.assertEqual(error.exception.code, "unclassified_outside_text")

    def test_layout_matching_and_rejections(self):
        profile = json.loads(PROFILES.read_text(encoding="utf-8"))["profiles"][0]
        self.assertTrue(matches_layout(profile, profile))

        shifted = deepcopy(profile)
        shifted["fonts"] = ["HGMaruGothicMPRO"]
        shifted["cells"][0][1][2] += 0.04
        self.assertFalse(matches_layout(shifted, profile))
        self.assertTrue(matches_layout(shifted, profile, tolerance=STRUCTURAL_GEOMETRY_TOLERANCE, allow_font_subset=True))

        unknown_font = deepcopy(shifted)
        unknown_font["fonts"] = ["UnknownFont"]
        self.assertFalse(matches_layout(unknown_font, profile, tolerance=STRUCTURAL_GEOMETRY_TOLERANCE, allow_font_subset=True))

        inverted = deepcopy(shifted)
        inverted["cells"][0][1][2] = inverted["cells"][0][1][0]
        self.assertFalse(matches_layout(inverted, profile, tolerance=STRUCTURAL_GEOMETRY_TOLERANCE, allow_font_subset=True))

    def test_schema_and_daily_total_validation(self):
        data = sample_menu_json()
        validate_result(data)
        self.assertEqual(total_warnings(data["days"][0]), [])

        bad = deepcopy(data)
        bad["days"][0]["printed_daily_totals"][0]["nutrition"]["energy_kcal"] += 100
        self.assertTrue(total_warnings(bad["days"][0]))


if __name__ == "__main__":
    unittest.main()
