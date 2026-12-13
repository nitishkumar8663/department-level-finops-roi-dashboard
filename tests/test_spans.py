"""Tests for the OTel-compatible span exporter."""
import json
import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from finops.spans import Span, SpanExporter, load_spans_jsonl, span_tokens

HEX32 = re.compile(r"^[0-9a-f]{32}$")
HEX16 = re.compile(r"^[0-9a-f]{16}$")


class TestSpanExporter(unittest.TestCase):
    def test_ids_are_hex_of_the_right_length(self):
        span = Span(name="draft-T1")
        self.assertRegex(span.trace_id, HEX32)
        self.assertRegex(span.span_id, HEX16)

    def test_end_time_is_not_before_start_time(self):
        span = Span(name="draft-T1").finish()
        self.assertGreaterEqual(
            span.end_time_unix_nano, span.start_time_unix_nano
        )

    def test_otlp_dict_names_the_service(self):
        span = Span(name="draft-T1").finish()
        resource = span.to_resource_dict()
        attrs = resource["resource"]["attributes"]
        self.assertIn(
            {"key": "service.name", "value": {"stringValue": "finops-roi-dashboard"}},
            attrs,
        )
        self.assertEqual(
            resource["scopeSpans"][0]["spans"][0]["name"], "draft-T1"
        )

    def test_jsonl_round_trip_preserves_spans_and_attributes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "spans.jsonl")
            exporter = SpanExporter(path)
            parent = exporter.start_span("triage-3-tickets")
            child = exporter.start_span(
                "draft-T1",
                parent=parent,
                **{
                    "finops.department": "support",
                    "llm.prompt_tokens": 120,
                    "llm.completion_tokens": 80,
                },
            )
            child.finish()
            parent.finish()
            exporter.export_jsonl()
            loaded = load_spans_jsonl(path)
            self.assertEqual(len(loaded), 2)
            by_name = {s.name: s for s in loaded}
            self.assertEqual(
                by_name["draft-T1"].attributes["finops.department"], "support"
            )
            self.assertEqual(span_tokens(by_name["draft-T1"]), (120, 80))
            self.assertEqual(
                by_name["draft-T1"].parent_span_id, by_name["triage-3-tickets"].span_id
            )
            self.assertEqual(
                by_name["draft-T1"].trace_id,
                by_name["triage-3-tickets"].trace_id,
            )

    def test_token_attributes_default_to_zero(self):
        span = Span(name="lookup-T1").finish()
        self.assertEqual(span_tokens(span), (0, 0))

    def test_parent_linkage(self):
        exporter = SpanExporter(os.path.join(tempfile.mkdtemp(), "s.jsonl"))
        parent = exporter.start_span("parent")
        child = exporter.start_span("child", parent=parent)
        self.assertEqual(child.parent_span_id, parent.span_id)
        self.assertEqual(child.trace_id, parent.trace_id)


if __name__ == "__main__":
    unittest.main()
