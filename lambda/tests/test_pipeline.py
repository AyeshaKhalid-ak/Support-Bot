"""
test_pipeline.py — V2 pipeline unit tests.

Covers:
  - noise gate behaviour
  - every router branch (the whole decision tree)
  - sender test-mode gating (dry-run)
  - llm JSON extraction
No network, no DB: router is pure; other pieces are tested at their seams.
"""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline import noise, router
from pipeline.llm import _extract_json
from pipeline.router import (
    ESCALATE, FEATURE_REQUEST, NEW_ISSUE, NOISE, QUESTION,
    REPEAT_ANSWER, STATUS_UPDATE, TASK_COMPLETED, TASK_STATUS, route,
)

OPEN_TASK = {"task_id": "t1", "name": "Fix sync", "status": "in progress", "date_closed": None}
CLOSED_TASK = {"task_id": "t2", "name": "Fix sync", "status": "closed/implemented", "date_closed": None}
CLOSED_BY_DATE = {"task_id": "t3", "name": "Fix fax", "status": "weird status", "date_closed": "2026-07-01"}


class TestNoiseGate(unittest.TestCase):
    def test_greetings_are_noise(self):
        for m in ("good morning team!", "thanks", "ok", "Hi everyone", "noted."):
            self.assertTrue(noise.is_noise(m), m)

    def test_short_actionable_not_noise(self):
        for m in ("fax broken", "help please?", "import failed"):
            self.assertFalse(noise.is_noise(m), m)

    def test_real_messages_not_noise(self):
        self.assertFalse(noise.is_noise("The HubSpot contact sync stopped working this morning"))

    def test_empty_is_noise(self):
        self.assertTrue(noise.is_noise(""))
        self.assertTrue(noise.is_noise("   "))


class TestRouterIssues(unittest.TestCase):
    def test_noise_intent_stops(self):
        d = route("noise", False, 0.0, None)
        self.assertEqual(d.branch, NOISE)
        self.assertFalse(d.needs_reply)

    def test_repeat_with_docs_answers_from_history(self):
        d = route("report_issue", True, 0.8, None)
        self.assertEqual(d.branch, REPEAT_ANSWER)
        self.assertFalse(d.needs_task_draft)

    def test_repeat_without_docs_falls_through_to_task_state(self):
        d = route("report_issue", True, 0.1, OPEN_TASK)
        self.assertEqual(d.branch, TASK_STATUS)

    def test_issue_task_completed_queues_suggestion_when_undocumented(self):
        d = route("report_issue", False, 0.1, CLOSED_TASK, documented=False)
        self.assertEqual(d.branch, TASK_COMPLETED)
        self.assertTrue(d.queue_suggestion)

    def test_issue_task_completed_no_suggestion_when_documented(self):
        d = route("report_issue", False, 0.1, CLOSED_TASK, documented=True)
        self.assertEqual(d.branch, TASK_COMPLETED)
        self.assertFalse(d.queue_suggestion)

    def test_date_closed_counts_as_completed(self):
        d = route("report_issue", False, 0.1, CLOSED_BY_DATE)
        self.assertEqual(d.branch, TASK_COMPLETED)

    def test_issue_open_task_reports_status(self):
        d = route("report_issue", False, 0.1, OPEN_TASK)
        self.assertEqual(d.branch, TASK_STATUS)
        self.assertFalse(d.needs_task_draft)

    def test_new_issue_drafts_task_no_suggestion_yet(self):
        d = route("report_issue", False, 0.1, None)
        self.assertEqual(d.branch, NEW_ISSUE)
        self.assertTrue(d.needs_task_draft)
        self.assertFalse(d.queue_suggestion)  # only AFTER resolution


class TestRouterOtherIntents(unittest.TestCase):
    def test_feature_request_creates_task_and_ack(self):
        d = route("request_change", False, 0.0, None)
        self.assertEqual(d.branch, FEATURE_REQUEST)
        self.assertTrue(d.needs_task_draft)

    def test_feature_request_already_tracked(self):
        d = route("request_change", False, 0.0, OPEN_TASK)
        self.assertEqual(d.branch, TASK_STATUS)
        self.assertFalse(d.needs_task_draft)

    def test_status_check_with_task(self):
        d = route("status_check", False, 0.0, OPEN_TASK)
        self.assertEqual(d.branch, STATUS_UPDATE)

    def test_status_check_with_history_only(self):
        d = route("status_check", True, 0.0, None)
        self.assertEqual(d.branch, STATUS_UPDATE)

    def test_status_check_with_nothing_escalates(self):
        d = route("status_check", False, 0.0, None)
        self.assertEqual(d.branch, ESCALATE)
        self.assertTrue(d.escalate)

    def test_question_with_docs(self):
        d = route("ask_question", False, 0.7, None)
        self.assertEqual(d.branch, QUESTION)

    def test_question_with_task_only(self):
        d = route("ask_question", False, 0.1, OPEN_TASK)
        self.assertEqual(d.branch, QUESTION)

    def test_question_with_nothing_escalates_not_guesses(self):
        d = route("ask_question", False, 0.1, None)
        self.assertEqual(d.branch, ESCALATE)
        self.assertTrue(d.escalate)

    def test_confidence_floor_boundary(self):
        self.assertEqual(route("ask_question", False, 0.45, None).branch, QUESTION)
        self.assertEqual(route("ask_question", False, 0.4499, None).branch, ESCALATE)


class TestSenderGate(unittest.TestCase):
    def test_test_mode_targets_output_channel(self):
        os.environ["SLACK_REPLY_MODE"] = "test"
        os.environ["SLACK_OUTPUT_CHANNEL"] = "CTEST"
        from pipeline import sender
        r = sender.send("hello", None, None, None, "CCLIENT", "123.45",
                        "gemini", "question", dry_run=True)
        self.assertEqual(r["mode"], "test")
        self.assertEqual(r["channel"], "CTEST")

    def test_thread_mode_targets_source_channel(self):
        os.environ["SLACK_REPLY_MODE"] = "thread"
        from pipeline import sender
        r = sender.send("hello", None, None, None, "CCLIENT", "123.45",
                        "gemini", "question", dry_run=True)
        self.assertEqual(r["mode"], "production")
        self.assertEqual(r["channel"], "CCLIENT")
        os.environ["SLACK_REPLY_MODE"] = "test"


class TestJsonExtraction(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(_extract_json('{"a": 1}'), {"a": 1})

    def test_fenced(self):
        self.assertEqual(_extract_json('```json\n{"a": 1}\n```'), {"a": 1})

    def test_embedded(self):
        self.assertEqual(_extract_json('Sure! {"a": 1} hope that helps'), {"a": 1})

    def test_garbage_raises(self):
        with self.assertRaises(Exception):
            _extract_json("no json here")


if __name__ == "__main__":
    unittest.main(verbosity=2)
