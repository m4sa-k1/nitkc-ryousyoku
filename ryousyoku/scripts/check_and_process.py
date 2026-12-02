import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path
from datetime import datetime, timezone, timedelta

import requests
import fitz  # PyMuPDF

PDF_URL = "https://www.kagawa-nct.ac.jp/dormitoryE/kondate.pdf"
FILES_DIR = "files"
IMAGES_DIR = "images"
DATA_DIR = "data"
HASH_FILE = os.path.join(DATA_DIR, "last_hash.txt")
MENUS_JSON = os.path.join(DATA_DIR, "menus.json")
SKIP_PERIODS_JSON = os.path.join(DATA_DIR, "skip_periods.json")

JST = timezone(timedelta(hours=9))
REVIEWED_PERIODS = Path(__file__).with_name("reviewed_menu_periods.json")


def is_in_skip_period():
    if not os.path.exists(SKIP_PERIODS_JSON):
        return False

    with open(SKIP_PERIODS_JSON, "r", encoding="utf-8") as f:
        skip_periods = json.load(f)

    today = datetime.now(JST).date()

    for period in skip_periods:
        start = datetime.strptime(period["start"], "%Y-%m-%d").date()
        end = datetime.strptime(period["end"], "%Y-%m-%d").date()
        if start <= today <= end:
            print(f"休止期間中です({period.get('note', '')}): {period['start']} 〜 {period['end']}")
            return True

    return False


def download_pdf():
    response = requests.get(PDF_URL, timeout=30)
    response.raise_for_status()
    return response.content


def calc_hash(data):
    return hashlib.sha256(data).hexdigest()


def load_last_hash():
    if not os.path.exists(HASH_FILE):
        return None
    with open(HASH_FILE, "r") as f:
        return f.read().strip()


def save_last_hash(hash_value):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(HASH_FILE, "w") as f:
        f.write(hash_value)


def extract_period_from_text(text):
    """旧形式のスラッシュ表記と、曜日付きの年月日表記を読み取る。"""
    text = unicodedata.normalize("NFKC", text)
    date_pattern = (r"(?<!\d)(\d{4})\s*(?:/\s*(\d{1,2})\s*/\s*(\d{1,2})(?!\d)"
                    r"|年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日)")
    weekday = r"\s*(?:\(\s*[月火水木金土日](?:曜日|曜)?\s*\))?\s*"
    matches = list(re.finditer(
        date_pattern + weekday + r"[~〜～]\s*" + date_pattern + weekday, text
    ))
    if not matches:
        return None

    periods = set()
    for match in matches:
        dates = []
        values = match.groups()
        for offset in (0, 5):
            year, slash_month, slash_day, month, day = values[offset:offset + 5]
            dates.append(datetime(int(year), int(slash_month or month), int(slash_day or day)))
        start_date, end_date = dates
        if not 0 <= (end_date - start_date).days <= 6:
            raise ValueError("献立の期間は開始日から7日以内である必要があります。")
        periods.add((start_date, end_date))
    if len(periods) != 1:
        raise ValueError("PDF内に異なる献立期間が複数あります。")
    start_date, end_date = periods.pop()

    return format_period(start_date, end_date)


def format_period(start_date, end_date):
    if not 0 <= (end_date - start_date).days <= 6:
        raise ValueError("献立の期間は開始日から7日以内である必要があります。")
    filename = f"{start_date:%Y%m%d}-{end_date:%Y%m%d}.pdf"
    weekdays = "月火水木金土日"
    def label(day):
        return f"{day.year}/{day.month}/{day.day}({weekdays[day.weekday()]})"
    period_label = f"{label(start_date)} - {label(end_date)}"

    return filename, period_label


def extract_period_from_pdf(pdf_source):
    """パスまたはPDFのバイト列から、先頭ページの献立期間を読み取る。"""
    data = pdf_source if isinstance(pdf_source, bytes) else Path(pdf_source).read_bytes()
    with fitz.open(stream=data, filetype="pdf") as doc:
        period = extract_period_from_text(doc[0].get_text())
    if period is not None:
        return period
    reviewed = json.loads(REVIEWED_PERIODS.read_text(encoding="utf-8")).get(calc_hash(data))
    if reviewed is None:
        return None
    return format_period(*(datetime.strptime(day, "%Y-%m-%d").date() for day in reviewed))


def save_pdf(pdf_bytes, filename):
    os.makedirs(FILES_DIR, exist_ok=True)
    path = os.path.join(FILES_DIR, filename)
    with open(path, "wb") as f:
        f.write(pdf_bytes)
    return path


def generate_png(pdf_path):
    os.makedirs(IMAGES_DIR, exist_ok=True)
    doc = fitz.open(pdf_path)
    page = doc[0]
    pix = page.get_pixmap(dpi=150)
    
    # Save as specific date-based PNG (e.g. 20260727-20260802.png)
    base_name = os.path.basename(pdf_path)
    if base_name.endswith('.pdf'):
        base_name = base_name[:-4]
    specific_png_path = os.path.join(IMAGES_DIR, f"{base_name}.png")
    pix.save(specific_png_path)
    
    doc.close()


def update_menus_json(filename, period_label):
    os.makedirs(DATA_DIR, exist_ok=True)
    if os.path.exists(MENUS_JSON):
        with open(MENUS_JSON, "r", encoding="utf-8") as f:
            menus = json.load(f)
    else:
        menus = []

    menus = [menu for menu in menus if menu["filename"] != filename]
    menus.append({
        "filename": filename,
        "period": period_label,
        "downloaded_at": datetime.now(JST).isoformat()
    })
    menus.sort(key=lambda menu: menu["filename"], reverse=True)

    with open(MENUS_JSON, "w", encoding="utf-8") as f:
        json.dump(menus, f, ensure_ascii=False, indent=2)


def main():
    if is_in_skip_period():
        return

    pdf_bytes = download_pdf()
    new_hash = calc_hash(pdf_bytes)
    old_hash = load_last_hash()

    if new_hash == old_hash:
        print("変更なし。処理を終了します。")
        return

    print("変更を検知しました。処理を開始します。")

    # 読み取れないPDFは保存せず、既存の献立とハッシュを維持してエラーにする。
    extracted = extract_period_from_pdf(pdf_bytes)
    if extracted is None:
        reports = os.environ.get("MENU_DIAGNOSTICS_DIR")
        if reports:
            directory = Path(reports)
            directory.mkdir(parents=True, exist_ok=True)
            (directory / f"unrecognized-period-{new_hash}.pdf").write_bytes(pdf_bytes)
        raise ValueError("PDFから献立期間を読み取れません。日付表記を確認してください。")
    filename, period_label = extracted
    print(f"PDFから期間を読み取りました: {period_label}")
    final_path = save_pdf(pdf_bytes, filename)

    generate_png(final_path)
    update_menus_json(filename, period_label)
    save_last_hash(new_hash)

    print(f"保存完了: {filename}")


if __name__ == "__main__":
    main()
