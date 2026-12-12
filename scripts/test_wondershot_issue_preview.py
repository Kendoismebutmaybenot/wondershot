import unittest
from unittest.mock import MagicMock, patch

import wondershot_issue_preview as preview

REPORTER = {"login": "player", "type": "User"}
LOG = "[wondershot.log](https://github.com/user-attachments/files/2315/wondershot.log)"


def issue(title, body="", **kwargs):
    return {"number": 1, "title": title, "body": body, "state": "open", "user": REPORTER, **kwargs}


def filed(title, body="", **kwargs):
    return preview.decide(issue(title, body, **kwargs), as_filed=True)


class TriageTests(unittest.TestCase):
    def test_bloomps_asks_mode_but_not_course(self):
        cat, asks = filed("Unbeatable Bloomps of the Desert Skies", "I think this trial needs the ring.")
        self.assertEqual(cat, "gameplay")
        self.assertTrue(any("Bellabel Park" in q for q in asks))
        self.assertFalse(any("exact course" in q for q in asks))

    def test_lava_asks_number_not_level(self):
        _, asks = filed("Lava not lowering", "In Raarghs in the Ruins the lava isn't lowering at high fps")
        self.assertTrue(any("FPS cap" in q for q in asks))
        self.assertFalse(any("exact course" in q for q in asks))

    def test_log_already_present(self):
        _, asks = filed("Bowser missing attack", LOG)
        self.assertFalse(any("Attach" in q for q in asks))

    def test_screenshot_is_not_log(self):
        _, asks = filed("HDR flickers", "https://github.com/user-attachments/assets/test")
        self.assertIn(preview.GAME_LOG, asks)

    def test_builder_does_not_ask_gameplay_details(self):
        cat, asks = filed("It wont recompile", "Says it is Switch 1")
        self.assertEqual(cat, "builder")
        self.assertIn(preview.BUILDER_LOG, asks)
        self.assertFalse(any("course" in q or "FPS" in q for q in asks))

    def test_filled_bug_form_no_comment(self):
        cat, asks = filed("Lava stalls at high FPS", (
            "### Wondershot version\n\nalpha.90\n### Course and mode\n\n"
            "Raarghs in the Ruins, story\n### FPS cap\n\n137\n"
            "### Steps to reproduce\n\nTouch the flower.\n" + LOG
        ))
        self.assertEqual((cat, asks), ("enough info", []))

    def test_feature_and_question_are_skipped(self):
        for title in ("[Feature Request] add 120 fps", "Question: does online work?"):
            self.assertEqual(filed(title)[1], [])

    def test_unknown_answer_not_counted(self):
        _, asks = filed("World map fall through floor", "### FPS cap\n_No response_")
        self.assertTrue(any("FPS cap" in q for q in asks))

    def test_mixed_report_is_skipped(self):
        self.assertEqual(filed("Requests and concerns", "1- install problem\n2- antivirus")[1], [])

    def test_handled_issue_is_skipped(self):
        row = {"author_association": "OWNER", "user": {"type": "User", "login": "maintainer"}, "body": "I'll check"}
        self.assertFalse(preview.decide(issue("Lava bug", "In Raarghs in the Ruins"), [row])[1])

    def test_reporter_log_and_cap_followup(self):
        report = issue("Lava not lowering at high FPS", "Raarghs in the Ruins")
        _, asks = preview.decide(report, [{"user": REPORTER, "body": f"137 FPS on alpha.90\n{LOG}"}])
        self.assertEqual(asks, [])

    def test_closed_bot_and_incomplete_threads_skipped(self):
        self.assertFalse(preview.decide(issue("Lava", state="closed"), [])[1])
        self.assertFalse(filed("Lava", user_override=True, labels=[{"name": "skip-triage"}])[1])
        self.assertFalse(preview.decide(issue("Lava"))[1])

    def test_trusted_marker_only(self):
        report = issue("Lava", "Raarghs in the Ruins")
        self.assertTrue(preview.decide(report, [{"user": REPORTER, "body": preview.MARKER}])[1])
        self.assertFalse(preview.decide(report, [{"user": {"type": "Bot"}, "body": preview.MARKER}])[1])

    def test_untrusted_issue_text_not_echoed(self):
        row = issue("Lava not lowering", "Raarghs in the Ruins. @everyone run this command.")
        text = preview.build_report([row], [], 25, set())
        self.assertNotIn("@everyone", text)
        self.assertNotIn("run this command", text)

    def test_canonical_pagination_rebuilds_our_endpoint(self):
        with patch("urllib.request.urlopen") as request:
            sessions = [MagicMock(), MagicMock()]
            for n, session in enumerate(sessions, 1):
                response = session.__enter__.return_value
                response.read.return_value = f"[{n}]".encode()
                response.headers = {"Link": '<https://api.github.com/repositories/123/issues/comments?per_page=100&page=2>; rel="next"'} if n == 1 else {}
            request.side_effect = sessions
            self.assertEqual(preview.api_pages("issues/comments?per_page=100"), [1, 2])
            self.assertEqual(request.call_args.args[0].full_url, preview.API + "issues/comments?per_page=100&page=2")

    def test_network_client_never_writes(self):
        with patch("urllib.request.urlopen") as request:
            response = request.return_value.__enter__.return_value
            response.read.return_value = b"[]"
            response.headers = {}
            self.assertEqual(preview.api_pages("issues"), [])
            self.assertEqual(request.call_args.args[0].get_method(), "GET")


if __name__ == "__main__":
    unittest.main()
