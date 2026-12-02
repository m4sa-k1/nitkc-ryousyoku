"""origin/mainの履歴からPDF本文に基づいて献立を復元する。

通常は復元予定を表示するだけ。--applyでPDF・対応する画像・一覧を書き戻す。
リモートへの書き込みは行わない。
"""

import argparse
import json
import re
from pathlib import Path
import subprocess

from check_and_process import extract_period_from_pdf


ROOT = Path(__file__).resolve().parents[2]
MENU_ROOT = ROOT / "ryousyoku"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def collect_history(ref):
    commits = git("rev-list", "--reverse", "--first-parent", ref, "--",
                  "ryousyoku/files", "ryousyoku/data/menus.json").decode().splitlines()
    recovered = {}
    parsed = {}
    for commit in commits:
        raw_menus = git("show", f"{commit}:ryousyoku/data/menus.json").decode("utf-8")
        # 初期の手編集された一覧には末尾カンマが残っている。
        menus = json.loads(re.sub(r",\s*]", "]", raw_menus))
        # 同名の重複レコードは、その時点の最新のダウンロード記録を使う。
        by_filename = {}
        for menu in menus:
            by_filename.setdefault(menu["filename"], menu)
        paths = git("ls-tree", "-r", "--name-only", commit,
                    "ryousyoku/files").decode().splitlines()
        for path in paths:
            if not path.endswith(".pdf"):
                continue
            old_name = Path(path).name
            blob = git("rev-parse", f"{commit}:{path}").decode().strip()
            if blob not in parsed:
                pdf = git("show", f"{commit}:{path}")
                period = extract_period_from_pdf(pdf)
                if period is None:
                    raise ValueError(f"期間を判定できません: {commit}:{path}")
                parsed[blob] = (period, pdf)
            (filename, label), pdf = parsed[blob]
            image_path = f"ryousyoku/images/{Path(old_name).stem}.png"
            image_exists = git("ls-tree", "--name-only", commit, image_path).strip()
            # 初期の履歴には日付別画像がない。同じPDFの後続履歴から取得する。
            if not image_exists:
                continue
            metadata = by_filename[old_name]
            recovered[filename] = {
                "menu": {"filename": filename, "period": label,
                         "downloaded_at": metadata["downloaded_at"]},
                "pdf": pdf,
                "image_source": f"{commit}:{image_path}",
                "pdf_source": f"{commit}:{path}",
            }
    # 画像が存在しないPDFを黙って取りこぼさない。
    expected = {period[0] for period, _ in parsed.values()}
    if expected != recovered.keys():
        raise ValueError(f"対応画像が見つかりません: {expected - recovered.keys()}")
    return recovered


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="origin/main")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    recovered = collect_history(args.ref)
    # すべての入力を検証・取得してから書き戻す。
    for filename, record in sorted(recovered.items()):
        record["png"] = git("show", record["image_source"])
        print(f"{filename} <- {record['pdf_source'][:12]}... "
              f"{record['pdf_source'].split(':', 1)[1]}")
    if not args.apply:
        print("確認のみ。復元するには --apply を指定してください。")
        return
    for filename, record in recovered.items():
        (MENU_ROOT / "files" / filename).write_bytes(record["pdf"])
        (MENU_ROOT / "images" / Path(filename).with_suffix(".png")).write_bytes(record["png"])
    menus = [recovered[name]["menu"] for name in sorted(recovered, reverse=True)]
    (MENU_ROOT / "data/menus.json").write_text(
        json.dumps(menus, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
