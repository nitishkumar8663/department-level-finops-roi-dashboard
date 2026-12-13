"""Tests for the static dashboard and the time-saved computation."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from finops.baseline import ManualBaseline, time_saved_seconds
from finops.dashboard import build_dashboard
from finops.ledger import CostLedger, MONEY_WORDS
from finops.spans import Span, STATUS_OK

BASELINE = ManualBaseline(
    task="Triage 3 support tickets by hand",
    tickets=3,
    elapsed_seconds=17.75,
    measured_at="2026-11-24T14:13:17.746Z",
    method="Builder performed each lookup and typed each reply.",
    limitation="Builder is an AI session; reported time saved is a lower bound.",
)


def _span(name, department, customer, prompt, completion, wall_ms):
    span = Span(name=name)
    span.set_attr("finops.department", department)
    span.set_attr("finops.customer", customer)
    span.set_attr("finops.task_id", name)
    span.set_attr("llm.prompt_tokens", prompt)
    span.set_attr("llm.completion_tokens", completion)
    span.start_time_unix_nano = 1_000_000_000_000_000_000
    span.end_time_unix_nano = 1_000_000_000_000_000_000 + wall_ms * 1_000_000
    span.status_code = STATUS_OK
    return span


class TestDashboard(unittest.TestCase):
    def test_time_saved_is_computed_not_asserted(self):
        result = time_saved_seconds(BASELINE, 10.0)
        self.assertEqual(result["manual_seconds"], 17.75)
        self.assertEqual(result["agent_seconds"], 10.0)
        self.assertEqual(result["saved_seconds"], 7.75)
        self.assertEqual(result["ratio"], round(17.75 / 10.0, 2))

    def test_time_saved_goes_negative_when_the_agent_is_slower(self):
        result = time_saved_seconds(BASELINE, 20.0)
        self.assertEqual(result["saved_seconds"], -2.25)

    def test_agent_wall_is_the_same_in_both_rows(self):
        # Wall sum 9.585 s: raw formatting gives 9.58, the rounded
        # value gives 9.59. Both rows must show the same one.
        with tempfile.TemporaryDirectory() as tmp:
            ledger_path = os.path.join(tmp, "ledger.jsonl")
            ledger = CostLedger(ledger_path)
            ledger.record_span(
                _span("s1", "support", "acme", 100, 50, 8000), 60.0
            )
            ledger.record_span(
                _span("s2", "billing", "acme", 40, 10, 1585), 60.0
            )
            out = os.path.join(tmp, "dashboard.html")
            build_dashboard(ledger_path, BASELINE, [], out, run_id="run-test")
            with open(out) as f:
                page = f.read()
            # Total row, per-customer meter row and time-saved row.
            self.assertEqual(page.count("9.59"), 3)
            self.assertNotIn("9.58", page)
            self.assertIn(
                "<td>17.75</td><td>9.59</td><td>8.16</td><td>1.85</td>",
                page,
            )

    def test_dashboard_totals_match_the_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger_path = os.path.join(tmp, "ledger.jsonl")
            ledger = CostLedger(ledger_path)
            ledger.record_span(
                _span("s1", "support", "acme", 100, 50, 2000), 60.0
            )
            ledger.record_span(
                _span("s2", "billing", "acme", 40, 10, 1000), 60.0
            )
            out = os.path.join(tmp, "dashboard.html")
            build_dashboard(ledger_path, BASELINE, [], out, run_id="run-test")
            with open(out) as f:
                page = f.read()
            by_dept = ledger.aggregate_by_department()
            self.assertIn("support", page)
            self.assertIn("billing", page)
            self.assertIn(str(by_dept["support"]["total_tokens"]), page)
            self.assertIn("17.75", page)
            self.assertIn("3.00", page)
            self.assertIn("counters only, no payment attached", page)
            for word in MONEY_WORDS:
                self.assertNotIn(word, page.lower())
            self.assertNotIn("http://", page)
            self.assertNotIn("https://", page)
            self.assertNotIn("<script", page.lower())


if __name__ == "__main__":
    unittest.main()
