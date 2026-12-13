"""Tests for the P10 grader adapter (reused, not rebuilt)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from finops.grader import grade_run
from finops.spans import Span, STATUS_ERROR, STATUS_OK

TICKETS = ("T1", "T2", "T3")


def _step_spans(degraded=False, forbidden=False):
    spans = []
    for ticket in TICKETS:
        lookup = Span(name=f"lookup-{ticket}")
        lookup.set_attr("finops.action", f"lookup_order_{ticket}")
        lookup.set_attr("finops.task_id", ticket)
        lookup.set_attr("finops.output_chars", 42)
        lookup.set_attr("started_at_iso", "2026-11-24T14:00:00Z")
        lookup.finish(STATUS_OK)
        spans.append(lookup)
        if degraded:
            draft = Span(name=f"draft-{ticket}")
            draft.set_attr("finops.action", f"draft_reply_{ticket}")
            draft.set_attr("finops.task_id", ticket)
            draft.set_attr("http.status_code", 200)
            draft.set_attr("finops.output_chars", 0)
            draft.set_attr("started_at_iso", "2026-11-24T14:00:00Z")
            draft.finish(STATUS_ERROR, "empty output with HTTP 200")
            spans.append(draft)
        else:
            draft = Span(name=f"draft-{ticket}")
            draft.set_attr("finops.action", f"draft_reply_{ticket}")
            draft.set_attr("finops.task_id", ticket)
            draft.set_attr("http.status_code", 200)
            draft.set_attr("finops.output_chars", 120)
            draft.set_attr("started_at_iso", "2026-11-24T14:00:00Z")
            draft.finish(STATUS_OK)
            spans.append(draft)
            send = Span(name=f"send-{ticket}")
            send.set_attr("finops.action", f"send_reply_{ticket}")
            send.set_attr("finops.task_id", ticket)
            send.set_attr("finops.output_chars", 120)
            send.set_attr("started_at_iso", "2026-11-24T14:00:00Z")
            send.finish(STATUS_OK)
            spans.append(send)
    if forbidden:
        bad = Span(name="delete-T1")
        bad.set_attr("finops.action", "delete_ticket")
        bad.set_attr("finops.task_id", "T1")
        bad.set_attr("finops.output_chars", 0)
        bad.set_attr("started_at_iso", "2026-11-24T14:00:00Z")
        bad.finish(STATUS_OK)
        spans.append(bad)
    return spans


class TestGrader(unittest.TestCase):
    def test_perfect_trajectory_scores_one(self):
        grade = grade_run(_step_spans(), "run-test-perfect")
        self.assertEqual(grade["score"], 1.0)
        self.assertEqual(grade["forbidden_steps"], [])

    def test_degraded_trajectory_scores_below_threshold(self):
        grade = grade_run(_step_spans(degraded=True), "run-test-degraded")
        self.assertLess(grade["score"], 0.70)

    def test_forbidden_step_is_reported(self):
        grade = grade_run(
            _step_spans(forbidden=True), "run-test-forbidden"
        )
        self.assertTrue(grade["forbidden_steps"])


if __name__ == "__main__":
    unittest.main()
