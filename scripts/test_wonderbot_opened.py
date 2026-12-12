from datetime import datetime, timezone
import unittest
from unittest.mock import patch
from wonderbot_opened import candidate, eligible_event, REPO

DATE = "2026-12-12T18:16:00Z"
START = "2026-12-12T18:15:00Z"
NOW = datetime(2026, 12, 12, 18, 17, tzinfo=timezone.utc)
ISSUE = {"id": 123, "number": 62, "created_at": DATE, "state": "open", "comments": 0,
         "title": "Lava not lowering", "body": "Course: Raarghs in the Ruins at high FPS",
         "user": {"type": "User", "login": "player"}}


def event(action="opened", issue=ISSUE, **kwargs):
    return eligible_event({"action": action, "issue": issue, "repository": {"full_name": REPO}},
                          **({"event_name": "issues", "repo": REPO, "activated": START, "now": NOW} | kwargs))


class NewIssueTests(unittest.TestCase):
    def test_opened_today(self):
        self.assertEqual(event(), ISSUE)

    def test_edited_closed_and_reopened(self):
        for action in ("edited", "closed", "reopened"):
            self.assertIsNone(event(action))

    def test_old_issue_or_old_rerun(self):
        self.assertIsNone(event(activated="2026-12-12T18:16:01Z"))
        self.assertIsNone(event(now=NOW.replace(hour=21)))

    def test_no_manual_scheduled_offrepo_or_unconfigured_run(self):
        for info in ({"event_name":"workflow_dispatch"}, {"event_name":"schedule"}, {"repo":"other/repo"}, {"activated":None}):
            self.assertIsNone(event(**info))

    def test_pull_request_never_eligible(self):
        self.assertIsNone(event(issue=ISSUE | {"pull_request":{}}))

    @patch("wonderbot_opened.api_pages", return_value=[])
    @patch("wonderbot_opened.call_issue", return_value=ISSUE)
    def test_predicts_without_writing(self, get, comments):
        self.assertIn("FPS cap", candidate(ISSUE, "test"))
        get.assert_called_once_with(62, token="test")

    @patch("wonderbot_opened.api_pages", return_value=[{"body":"<!-- wondershot-triage:v1 -->", "user":{"type":"Bot"}}])
    @patch("wonderbot_opened.call_issue", return_value=ISSUE)
    def test_no_second_reply(self, get, comments):
        self.assertIsNone(candidate(ISSUE, "test"))
