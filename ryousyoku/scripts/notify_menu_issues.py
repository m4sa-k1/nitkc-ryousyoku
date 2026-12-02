"""Reconcile menu failures with bot-owned GitHub Issues; stdlib only.

Unchanged incidents cause no writes. A complete published summary is required
before closing meal incidents. No PDF text is copied into notifications.
"""
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

PREFIX = "<!-- ryousyoku-menu-alert:v1:"
BOT = "github-actions[bot]"
FILENAME = re.compile(r"[0-9]{8}-[0-9]{8}\.pdf")
STATUSES = {"ready", "pending_review", "review_mismatch", "unavailable"}
REASONS = {
    "unknown_layout": "表の配置・セル結合・フォントが対応済みの書式と一致しません。",
    "suspected_notice": "料理欄に案内と思われる表現があり、料理として確定できません。",
    "printed_total_mismatch": "原本の1日合計と各食の栄養値を照合できません。",
    "unknown_graphics": "図形化された文字など、未対応の描画構成があります。",
    "pending_review": "新しいPDFの原本照合・承認が必要です。",
    "review_mismatch": "照合済みPDFからの抽出結果が承認済みの内容と一致しません。",
    "filename_period": "PDF内の期間とファイル名が一致しません。",
    "no_text": "PDFから文字を取得できません。",
    "scanned_menu": "スキャン原本の期間は照合済みです。文字献立・栄養データには原本との照合が必要です。",
    "page_count": "PDFのページ数が対応範囲と異なります。",
    "option_mismatch": "料理と栄養欄の選択肢が一致しません。",
}


def marker(key):
    return PREFIX + key + " -->"


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def summary_entries(path):
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict) or value.get("schema_version") != 1 or not isinstance(value.get("menus"), list) or not value["menus"]:
        raise ValueError("Incomplete extraction summary")
    seen = set()
    for row in value["menus"]:
        if not isinstance(row, dict) or not FILENAME.fullmatch(row.get("filename", "")):
            raise ValueError("Invalid filename")
        if row["filename"] in seen or row.get("status") not in STATUSES:
            raise ValueError("Invalid summary state")
        if not re.fullmatch(r"[a-f0-9]{64}", row.get("source_sha256", "")):
            raise ValueError("Invalid PDF hash")
        seen.add(row["filename"])
    return value["menus"]


def plan_alerts(entries, outcomes, repository, server, run_url, artifact_url=""):
    workflow = f"{server}/{repository}/actions/workflows/check-menu.yml"
    problems = {}
    healthy = set()
    stage_names = {"setup": "Python環境の準備", "dependencies": "依存ライブラリの準備",
                   "download": "公式PDFの取得・画像更新", "artifact": "診断結果の保存", "publish": "データのcommit・push"}
    failed = [name for name in stage_names if outcomes.get(name) in {"failure", "cancelled"}]
    if entries is None:
        failed.append("summary")
    elif outcomes.get("extract") != "success" and all(row["status"] == "ready" for row in entries):
        failed.append("extract")
    published = outcomes.get("publish") == "success"
    if entries is not None:
        for row in entries:
            key = "week:" + row["filename"]
            if row["status"] == "ready":
                if published:
                    healthy.add(key)
                continue
            reason = row.get("reason", row["status"])
            # Diagnostic codes are controlled identifiers, never raw text from the PDF.
            code = reason if isinstance(reason, str) and re.fullmatch(r"[a-z0-9_]{1,80}", reason) else "unknown"
            start, end = row["filename"][:-4].split("-")
            period = f"{start[:4]}/{start[4:6]}/{start[6:]} ～ {end[:4]}/{end[4:6]}/{end[6:]}"
            path = quote(row["filename"], safe="")
            state = "PDF・画像の更新処理と、JSON公開状態の保存は成功しました。該当週の文字・栄養データは保留中です。" if published and outcomes.get("download") == "success" else "取得・公開処理も完了していない可能性があります。実行ログを確認してください。"
            detail = REASONS.get(code, "献立の抽出・検証に失敗しました。診断結果を確認してください。")
            signature = fingerprint({"row": row, "published": published, "download": outcomes.get("download")})
            body = f"対象期間：{period}\n\n{detail}\n\n- 状態：`{row['status']}`\n- 診断コード：`{code}`\n- PDF SHA-256：`{row['source_sha256']}`\n- [対象の原本PDF]({server}/{repository}/blob/main/ryousyoku/files/{path})\n\n{state}"
            problems[key] = (f"[献立データ] {period} の確認が必要です", body, signature)
    if failed:
        labels = [stage_names.get(name, "抽出結果の作成・読み取り") for name in failed]
        problems["pipeline"] = ("[献立更新] 自動処理の確認が必要です",
            "正常完了を確認できなかった処理：\n\n" + "\n".join("- " + label for label in labels) +
            "\n\nPDF・画像・JSONの更新状態は実行ログで確認してください。既存の週別Issueは解決扱いにしていません。",
            fingerprint({"failed": failed, "outcomes": outcomes}))
    elif entries is not None and all(outcomes.get(name) == "success" for name in stage_names):
        healthy.add("pipeline")
    for key, (title, detail, signature) in list(problems.items()):
        links = f"\n\n- [検出時の実行ログ]({run_url})\n- [最新の更新処理・診断成果物]({workflow})"
        if artifact_url:
            links += f"\n- [検出時の診断成果物（保存期間30日）]({artifact_url})"
        body = marker(key) + f"\n<!-- incident:{signature} -->\n\n" + detail + links +             "\n\n同じ内容の異常では新しいIssueやコメントを作成しません。正常な公開を確認すると自動で閉じ、再発時は同じIssueを再開します。"
        problems[key] = {"title": title, "body": body, "signature": signature}
    return problems, healthy


def reconcile(client, problems, healthy, dry_run=False):
    owned = {}
    for issue in client.list_issues():
        if issue.get("pull_request") or issue.get("user", {}).get("login") != BOT:
            continue
        match = re.match(re.escape(PREFIX) + r"(pipeline|week:[0-9]{8}-[0-9]{8}\.pdf) -->", issue.get("body") or "")
        if match:
            owned.setdefault(match[1], issue)
    actions = []
    for key, problem in problems.items():
        issue = owned.get(key)
        if issue is None:
            actions.append(("create", key))
            if not dry_run:
                client.create_issue({"title": problem["title"], "body": problem["body"]})
        elif issue["state"] == "closed" or f"<!-- incident:{problem['signature']} -->" not in issue["body"]:
            actions.append(("update", key))
            if not dry_run:
                client.update_issue(issue["number"], {"title": problem["title"], "body": problem["body"], "state": "open", "state_reason": "reopened"})
    for key in healthy:
        issue = owned.get(key)
        if issue and issue["state"] == "open":
            actions.append(("close", key))
            if not dry_run:
                client.update_issue(issue["number"], {"state": "closed", "state_reason": "completed",
                    "body": issue["body"] + "\n\n自動確認：対象の更新・公開が正常になったため解決しました。"})
    return actions


class GitHubClient:
    def __init__(self, repository, token, api_url):
        self.base = api_url.rstrip("/") + "/repos/" + repository
        self.token = token

    def request(self, method, path, body=None):
        request = Request(self.base + path, method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Authorization": "Bearer " + self.token, "Accept": "application/vnd.github+json",
                     "Content-Type": "application/json", "X-GitHub-Api-Version": "2022-11-28"})
        with urlopen(request, timeout=30) as response:
            return json.load(response)

    def list_issues(self):
        page = 1
        while True:
            rows = self.request("GET", "/issues?" + urlencode({"state": "all", "per_page": 100, "page": page}))
            yield from rows
            if len(rows) < 100:
                return
            page += 1

    def create_issue(self, body):
        return self.request("POST", "/issues", body)

    def update_issue(self, number, body):
        return self.request("PATCH", f"/issues/{number}", body)


def main():
    env = os.environ
    repository = env["GITHUB_REPOSITORY"]
    server = env.get("GITHUB_SERVER_URL", "https://github.com")
    run_url = f"{server}/{repository}/actions/runs/{env['GITHUB_RUN_ID']}"
    outcomes = {key: env.get(key.upper() + "_OUTCOME", "skipped") for key in
                ("setup", "dependencies", "download", "extract", "artifact", "publish")}
    try:
        entries = summary_entries(env.get("MENU_SUMMARY", "menu-extraction-reports/summary.json"))
    except (OSError, ValueError, TypeError):
        entries = None
    problems, healthy = plan_alerts(entries, outcomes, repository, server, run_url, env.get("ARTIFACT_URL", ""))
    client = GitHubClient(repository, env["GH_TOKEN"], env.get("GITHUB_API_URL", "https://api.github.com"))
    dry_run = env.get("GITHUB_REF") != "refs/heads/main" or env.get("ALERT_DRY_RUN") == "true"
    print(json.dumps({"dry_run": dry_run, "actions": reconcile(client, problems, healthy, dry_run)}, ensure_ascii=True))


if __name__ == "__main__":
    main()
