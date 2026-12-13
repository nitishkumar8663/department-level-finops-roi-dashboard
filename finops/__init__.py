"""Department-level FinOps and ROI dashboard.

Span exporter, cost-attribution ledger, time-saved dashboard,
silent-failure alerter and billing meters. Stdlib only.
Cost is watts and wall time, not money.
"""
from .spans import Span, SpanExporter, load_spans_jsonl
from .ledger import CostLedger
from .alerter import AlertLog, AlertPolicy

__all__ = ["Span", "SpanExporter", "load_spans_jsonl", "CostLedger", "AlertLog", "AlertPolicy"]
