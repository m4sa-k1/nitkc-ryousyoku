from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from notify_menu_issues import (GitHubClient, BOT, marker, plan_alerts, reconcile, summary_entries)


class FakeClient:
    def __init__(self, issues=()):
        self.issues = deepcopy(list(issues))
        self.writes = []

    def list_issues(self):
        return self.issues

    def create_issue(self, body):
        self.writes.append(("create", body))
        self.issues.append(dict(body, number=len(self.issues) + 1, state="open", user={"login": BOT}))

    def update_issue(self, number, body):
        self.writes.append(("update", number, body))
        next(issue for issue in self.issues if issue["number"] == number).update(body)


class NotificationTests(unittest.TestCase):
    def setUp(self):
        self.row = {"filename": "20261102-20261108.pdf", "source_sha256": "a" * 64,
                    "parser_version": "1", "status": "pending_review", "reason": "pending_review"}
        self.outcomes = {name: "success" for name in ("setup", "dependencies", "download", "extract", "artifact", "publish")}
        self.outcomes["extract"] = "failure"

    def plan(self, entries=None, outcomes=None, run="https://github.com/owner/repo/actions/runs/1"):
        return plan_alerts([self.row] if entries is None else entries, outcomes or self.outcomes,
                           "owner/repo", "https://github.com", run, run + "/artifacts/1")

    def test_create_contains_period_reason_source_and_diagnostics(self):
        client = FakeClient()
        problems, healthy = self.plan()
        self.assertEqual(reconcile(client, problems, healthy), [("create", "week:20261102-20261108.pdf")])
        body = client.issues[0]["body"]
        for text in ("2026/11/02", "pending_review", "a" * 64, "/blob/main/ryousyoku/files/", "/artifacts/", "保留中"):
            self.assertIn(text, body)

    def test_identical_incident_next_day_does_not_write_or_comment(self):
        client = FakeClient()
        reconcile(client, *self.plan())
        writes = len(client.writes)
        self.assertEqual(reconcile(client, *self.plan(run="https://github.com/owner/repo/actions/runs/2")), [])
        self.assertEqual(len(client.writes), writes)

    def test_changed_problem_updates_same_issue_and_recurrence_reopens(self):
        client = FakeClient()
        reconcile(client, *self.plan())
        self.row.update(status="unavailable", reason="option_mismatch")
        reconcile(client, *self.plan())
        self.assertEqual(len(client.issues), 1)
        self.assertIn("option_mismatch", client.issues[0]["body"])
        good = dict(self.row, status="ready")
        outcomes = dict(self.outcomes, extract="success")
        reconcile(client, *self.plan([good], outcomes))
        self.assertEqual(client.issues[0]["state"], "closed")
        self.assertEqual(reconcile(client, *self.plan()), [("update", "week:20261102-20261108.pdf")])
        self.assertEqual(client.issues[0]["state"], "open")

    def test_other_week_failure_does_not_prevent_resolved_week_closure(self):
        client = FakeClient()
        reconcile(client, *self.plan())
        good = dict(self.row, status="ready")
        bad = dict(self.row, filename="20261109-20261115.pdf")
        reconcile(client, *self.plan([good, bad]))
        self.assertEqual(client.issues[0]["state"], "closed")
        self.assertEqual(client.issues[1]["state"], "open")

    def test_held_scan_does_not_keep_a_recovered_pipeline_issue_open(self):
        self.row.update(status="unavailable", reason="scanned_menu")
        problems, healthy = self.plan()
        self.assertIn("pipeline", healthy)
        self.assertIn("week:" + self.row["filename"], problems)
        problems, healthy = self.plan(outcomes=dict(self.outcomes, download="failure"))
        self.assertNotIn("pipeline", healthy)
        self.assertIn("pipeline", problems)

    def test_incomplete_or_unpublished_results_never_close_existing_week_issue(self):
        client = FakeClient()
        reconcile(client, *self.plan())
        failed = dict(self.outcomes, publish="failure")
        reconcile(client, *self.plan([dict(self.row, status="ready")], failed))
        self.assertEqual(client.issues[0]["state"], "open")
        problems, healthy = plan_alerts(None, failed, "owner/repo", "https://github.com", "https://example.com/run")
        reconcile(client, problems, healthy)
        self.assertEqual(client.issues[0]["state"], "open")
        self.assertTrue(any(marker("pipeline") in issue["body"] for issue in client.issues))

    def test_user_issues_and_pull_requests_are_never_edited(self):
        key = "week:20261102-20261108.pdf"
        client = FakeClient([{"number": 1, "body": marker(key), "state": "open", "user": {"login": "owner"}},
                             {"number": 2, "body": marker(key), "state": "open", "user": {"login": BOT}, "pull_request": {"url": "x"}}])
        reconcile(client, *self.plan())
        self.assertEqual([entry["state"] for entry in client.issues[:2]], ["open", "open"])
        self.assertEqual([action[0] for action in client.writes], ["create"])

    def test_branch_dry_run_creates_no_real_notifications(self):
        client = FakeClient()
        self.assertTrue(reconcile(client, *self.plan(), dry_run=True))
        self.assertEqual(client.writes, [])

    def test_pdf_text_cannot_insert_mentions_into_notifications(self):
        self.row["reason"] = "@everyone <script>"
        problems, _ = self.plan()
        self.assertNotIn("@everyone", next(iter(problems.values()))["body"])

    def test_summary_must_be_complete_unique_and_well_formed(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[2]) as temporary:
            path = Path(temporary) / "summary.json"
            for value in ({}, {"schema_version": 1, "menus": []}, {"schema_version": 1, "menus": [self.row, self.row]},
                          {"schema_version": 1, "menus": [dict(self.row, filename="../x.pdf")]},
                          {"schema_version": 1, "menus": [dict(self.row, status="unknown")]}):
                path.write_text(json.dumps(value), encoding="utf-8")
                with self.assertRaises(ValueError): summary_entries(path)
            path.write_text(json.dumps({"schema_version": 1, "menus": [self.row]}), encoding="utf-8")
            self.assertEqual(summary_entries(path), [self.row])

    def test_github_issue_listing_reads_all_pages(self):
        client = GitHubClient("owner/repo", "fake", "https://api.github.com")
        with patch.object(client, "request", side_effect=[[{"number": i} for i in range(100)], [{"number": 101}]]) as request:
            self.assertEqual(len(list(client.list_issues())), 101)
            self.assertIn("page=2", request.call_args.args[1])


if __name__ == "__main__":
    unittest.main()
