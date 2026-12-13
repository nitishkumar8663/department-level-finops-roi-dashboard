"""Tests for the silent-failure alerter (policy reused from #14)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from finops.alerter import AlertLog, AlertPolicy, span_failed
from finops.spans import Span, STATUS_ERROR, STATUS_OK


def _history(scores, forbidden=None):
    forbidden = forbidden or {}
    return [
        {
            "run_id": f"run-{n}",
            "score": score,
            "forbidden_steps": forbidden.get(n, []),
        }
        for n, score in enumerate(scores, start=1)
    ]


def _span(http_status=None, output_chars=None, error=False):
    span = Span(name="draft-T1")
    if http_status is not None:
        span.set_attr("http.status_code", http_status)
    if output_chars is not None:
        span.set_attr("finops.output_chars", output_chars)
    span.finish(STATUS_ERROR if error else STATUS_OK, "boom" if error else "")
    return span


class TestAlertPolicy(unittest.TestCase):
    def setUp(self):
        self.policy = AlertPolicy()

    def test_three_consecutive_below_threshold_fires(self):
        decision = self.policy.evaluate_scores(_history([0.5, 0.4, 0.6]))
        self.assertTrue(decision["alert"])
        self.assertIn("3 consecutive", decision["reason"])
        self.assertEqual(decision["streak"], 3)

    def test_two_below_then_one_above_does_not_fire(self):
        decision = self.policy.evaluate_scores(_history([0.5, 0.4, 0.9]))
        self.assertFalse(decision["alert"])
        self.assertEqual(decision["streak"], 0)

    def test_one_below_threshold_alone_does_not_fire(self):
        decision = self.policy.evaluate_scores(_history([0.9, 0.5]))
        self.assertFalse(decision["alert"])
        self.assertEqual(decision["streak"], 1)

    def test_score_at_threshold_resets_the_streak(self):
        decision = self.policy.evaluate_scores(_history([0.5, 0.5, 0.70]))
        self.assertFalse(decision["alert"])

    def test_forbidden_step_fires_immediately(self):
        history = _history([0.9], forbidden={1: ["abc123"]})
        decision = self.policy.evaluate_scores(history)
        self.assertTrue(decision["alert"])
        self.assertEqual(decision["rule"], "forbidden_step")

    def test_http_200_with_empty_output_counts_as_failed(self):
        span = _span(http_status=200, output_chars=0)
        self.assertTrue(span_failed(span))

    def test_http_200_with_output_does_not_count_as_failed(self):
        span = _span(http_status=200, output_chars=120)
        self.assertFalse(span_failed(span))

    def test_error_rate_above_threshold_fires(self):
        spans = [_span(error=True), _span(), _span(), _span()]
        decision = self.policy.evaluate_error_rate(spans, "run-x")
        self.assertFalse(decision["alert"])
        spans = [_span(error=True), _span(error=True), _span(), _span()]
        decision = self.policy.evaluate_error_rate(spans, "run-x")
        self.assertTrue(decision["alert"])
        self.assertEqual(decision["error_rate"], 0.5)

    def test_error_rate_at_threshold_does_not_fire(self):
        spans = [_span(error=True), _span(), _span(), _span()]
        decision = self.policy.evaluate_error_rate(spans, "run-x")
        self.assertEqual(decision["error_rate"], 0.25)
        self.assertFalse(decision["alert"])

    def test_empty_span_window_does_not_fire(self):
        decision = self.policy.evaluate_error_rate([], "run-x")
        self.assertFalse(decision["alert"])

    def test_alert_log_writes_entry_with_timestamp_reason_and_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "alerts.jsonl")
            log = AlertLog(path)
            entry = log.fire(
                {"rule": "score_streak", "reason": "score below 0.7 for 3 runs"},
                ["run-1", "run-2", "run-3"],
            )
            self.assertEqual(entry["seq"], 1)
            self.assertIn("ts", entry)
            self.assertEqual(entry["run_ids"], ["run-1", "run-2", "run-3"])
            self.assertEqual(len(log.entries()), 1)


if __name__ == "__main__":
    unittest.main()
