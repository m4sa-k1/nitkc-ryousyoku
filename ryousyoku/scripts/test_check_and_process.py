import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import check_and_process as menu


ROOT = Path(__file__).resolve().parents[1]


class PeriodTests(unittest.TestCase):
    def test_supported_date_formats(self):
        for text in [
            "期間：2026/10/26～2026/11/1\n968 kcal",
            "年月日\n：2026年10月26日(月) ～2026年11月1日(日)",
            "年月日 ：2026年10月26日 (月) ～ 2026年11月1日 (日)",
            "２０２６年１０月２６日（月）〜２０２６年１１月１日（日）",
            "2026 / 10 / 26\n~\n2026 / 11 / 1",
        ]:
            with self.subTest(text=text):
                self.assertEqual(menu.extract_period_from_text(text), (
                    "20261026-20261101.pdf", "2026/10/26(月) - 2026/11/1(日)"))

    def test_short_week_and_actual_weekday(self):
        self.assertEqual(menu.extract_period_from_text("2026/9/30～2026/10/4"), (
            "20260930-20261004.pdf", "2026/9/30(水) - 2026/10/4(日)"))

    def test_year_boundary(self):
        self.assertEqual(menu.extract_period_from_text(
            "2026年12月28日(月)～2027年1月3日(日)")[0], "20261228-20270103.pdf")

    def test_unknown_format(self):
        self.assertIsNone(menu.extract_period_from_text("日付不明"))

    def test_invalid_or_ambiguous_dates(self):
        for text in ["2026/2/30～2026/3/1", "2026/11/8～2026/11/2",
                     "2026/11/2～2026/12/8",
                     "2026/11/2～2026/11/8\n2026/11/9～2026/11/15"]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                menu.extract_period_from_text(text)


class ProcessingTests(unittest.TestCase):
    def test_unknown_period_does_not_change_archive_or_hash(self):
        with patch.object(menu, "is_in_skip_period", return_value=False), \
             patch.object(menu, "download_pdf", return_value=b"unknown"), \
             patch.object(menu, "load_last_hash", return_value="old"), \
             patch.object(menu, "extract_period_from_pdf", return_value=None), \
             patch.object(menu, "save_pdf") as save_pdf, \
             patch.object(menu, "generate_png") as generate_png, \
             patch.object(menu, "update_menus_json") as update_json, \
             patch.object(menu, "save_last_hash") as save_hash:
            with self.assertRaises(ValueError):
                menu.main()
            for writer in (save_pdf, generate_png, update_json, save_hash):
                writer.assert_not_called()

    def test_same_period_update_replaces_record_and_sorts_by_date(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            target = Path(temp) / "menus.json"
            with patch.object(menu, "DATA_DIR", temp), patch.object(menu, "MENUS_JSON", target):
                menu.update_menus_json("20261109-20261115.pdf", "next")
                menu.update_menus_json("20261102-20261108.pdf", "old")
                menu.update_menus_json("20261102-20261108.pdf", "corrected")
            rows = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["period"], "next")
            self.assertEqual(rows[1]["period"], "corrected")


if __name__ == "__main__":
    unittest.main()
