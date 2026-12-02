"""Publish reviewed PDF/results or new PDFs passing known-layout validation.

Run from any directory. No network access or Git writes. Unrecognized layouts,
ambiguous content and inconsistent totals remain unavailable for publication.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

from menu_extract import ExtractionError, PARSER_VERSION, extract_menu
from auto_publication import validate_automatic

ROOT = Path(__file__).resolve().parents[2]
REVIEW_DIR = ROOT / "tests/fixtures/menu_expected"


def canonical_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def result_hash(value):
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def review_status(result, manifest):
    reviewed = manifest.get(result["source"]["sha256"])
    if reviewed is None:
        return "pending_review"
    if reviewed["result_sha256"] != result_hash(result):
        return "review_mismatch"
    return "ready"


def extract_archive(files_dir, output_dir, report_dir, review_dir=REVIEW_DIR):
    files_dir, output_dir, report_dir, review_dir = map(Path, (files_dir, output_dir, report_dir, review_dir))
    manifest = json.loads((review_dir / "manifest.json").read_text(encoding="utf-8"))
    entries = []
    for path in sorted(files_dir.glob("*.pdf"), reverse=True):
        data = path.read_bytes()
        for suffix in (".candidate.json", ".error.json"):
            (report_dir / path.with_suffix(suffix).name).unlink(missing_ok=True)
        entry = {"filename": path.name, "source_sha256": hashlib.sha256(data).hexdigest(),
                 "parser_version": PARSER_VERSION}
        try:
            result = extract_menu(data)
            if result["source"]["filename"] != path.name:
                raise ExtractionError("filename_period", "PDF内の期間とファイル名が異なります")
            entry["status"] = review_status(result, manifest)
            if entry["status"] == "pending_review":
                try:
                    profile = validate_automatic(data, result)
                    entry.update(status="ready", approval={"method": "automatic_checks", "layout_profile": profile})
                except ExtractionError as error:
                    entry["reason"] = error.code
                    write_json(report_dir / path.with_suffix(".error.json").name,
                               {**entry, "detail": str(error)})
            write_json(report_dir / path.with_suffix(".candidate.json").name, result)
            if entry["status"] == "ready":
                entry["path"] = path.with_suffix(".json").name
                write_json(output_dir / entry["path"], result)
            else:
                entry.setdefault("reason", entry["status"])
        except (ExtractionError, ValueError, RuntimeError) as error:
            entry.update(status="unavailable", reason=getattr(error, "code", "invalid_pdf"))
            write_json(report_dir / path.with_suffix(".error.json").name,
                       {**entry, "detail": str(error)})
        if entry["status"] != "ready":
            # A previous revision must not remain available under the current period URL.
            stale = output_dir / path.with_suffix(".json").name
            stale.unlink(missing_ok=True)
        entries.append(entry)
    # Remove published JSONs no longer backed by an input PDF.
    current = {entry.get("path") for entry in entries}
    for old in output_dir.glob("*.json"):
        if old.name != "index.json" and old.name not in current:
            old.unlink()
    index = {"schema_version": 1, "menus": entries}
    write_json(output_dir / "index.json", index)
    write_json(report_dir / "summary.json", index)
    return entries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--files", type=Path, default=ROOT / "ryousyoku/files")
    parser.add_argument("--output", type=Path, default=ROOT / "ryousyoku/data/parsed")
    parser.add_argument("--reports", type=Path, default=ROOT / ".menu-work/reports")
    parser.add_argument("--allow-held", action="store_true",
                        help="Return success for held weeks when checking committed output")
    args = parser.parse_args()
    entries = extract_archive(args.files, args.output, args.reports)
    for entry in entries:
        print(f"{entry['status']}: {entry['filename']}")
    if not entries or (not args.allow_held and any(entry["status"] != "ready" for entry in entries)):
        print("未確認または抽出失敗のPDFがあります。候補と診断を確認してください。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
