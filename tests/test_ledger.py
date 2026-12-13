"""Tests for the cost-attribution ledger and billing meters."""
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from finops.ledger import CostLedger, LedgerError, MONEY_WORDS
from finops.spans import Span, STATUS_OK


def _span(name, department, customer, prompt=10, completion=5, wall_ms=100):
    span = Span(name=name)
    span.set_attr("finops.department", department)
    span.set_attr("finops.customer", customer)
    span.set_attr("finops.task_id", name)
    span.set_attr("llm.prompt_tokens", prompt)
    span.set_attr("llm.completion_tokens", completion)
    span.start_time_unix_nano = 1_000_000_000_000_000_000
    span.end_time_unix_nano = (
        1_000_000_000_000_000_000 + wall_ms * 1_000_000
    )
    span.status_code = STATUS_OK
    return span


class TestCostLedger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "ledger.jsonl")
        self.ledger = CostLedger(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_sequence_numbers_are_contiguous_from_one(self):
        for name in ("s1", "s2", "s3"):
            self.ledger.record_span(
                _span(name, "support", "acme"), 50.0
            )
        seqs = [e["seq"] for e in self.ledger.entries()]
        self.assertEqual(seqs, [1, 2, 3])

    def test_department_totals_equal_the_sum_of_spans(self):
        self.ledger.record_span(
            _span("s1", "support", "acme", prompt=100, completion=50, wall_ms=2000),
            60.0,
        )
        self.ledger.record_span(
            _span("s2", "support", "acme", prompt=40, completion=10, wall_ms=1000),
            60.0,
        )
        self.ledger.record_span(
            _span("s3", "billing", "acme", prompt=70, completion=30, wall_ms=500),
            60.0,
        )
        by_dept = self.ledger.aggregate_by_department()
        self.assertEqual(by_dept["support"]["total_tokens"], 200)
        self.assertEqual(by_dept["support"]["wall_seconds"], 3.0)
        self.assertAlmostEqual(
            by_dept["support"]["energy_wh"], 60.0 * 3.0 / 3600.0, places=6
        )
        self.assertEqual(by_dept["billing"]["total_tokens"], 100)

    def test_recording_the_same_span_twice_is_rejected(self):
        span = _span("s1", "support", "acme")
        self.ledger.record_span(span, 50.0)
        with self.assertRaises(LedgerError):
            self.ledger.record_span(span, 50.0)

    def test_unfinished_span_is_rejected(self):
        span = Span(name="s1")
        with self.assertRaises(LedgerError):
            self.ledger.record_span(span, 50.0)

    def test_billing_meter_read_is_idempotent(self):
        self.ledger.record_span(
            _span("s1", "support", "acme", prompt=100, completion=50), 50.0
        )
        first = self.ledger.billing_meters()
        second = self.ledger.billing_meters()
        self.assertEqual(first, second)
        self.assertEqual(first["acme"]["total_tokens"], 150)
        self.assertEqual(len(self.ledger.entries()), 1)

    def test_no_money_string_in_ledger_or_meters(self):
        self.ledger.record_span(_span("s1", "support", "acme"), 50.0)
        self.ledger.record_span(_span("s2", "billing", "globex"), 50.0)
        blob = str(self.ledger.entries()) + str(self.ledger.billing_meters())
        for word in MONEY_WORDS:
            self.assertNotIn(word, blob.lower())

    def test_replay_rebuilds_state(self):
        self.ledger.record_span(_span("s1", "support", "acme"), 50.0)
        reopened = CostLedger(self.path)
        self.assertEqual(len(reopened.entries()), 1)
        self.assertEqual(reopened.entries()[0]["seq"], 1)


if __name__ == "__main__":
    unittest.main()
