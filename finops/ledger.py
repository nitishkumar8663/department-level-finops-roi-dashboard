"""Cost-attribution ledger and billing meters.

Pattern reused from the A2A commerce gateway escrow ledger: append-only JSONL, fsynced on every write, sequence numbers
from 1, state rebuilt by replaying the file. The escrow ledger moved
money states; this ledger moves usage counters only. There is no
amount field, no charge method, and no live charge ever runs.

Each entry records one finished span: tokens, wall time, sampled
watts and derived energy, per department and per customer. Billing
meters are counters derived from the ledger: spans, tokens, wall
time and energy per customer. Reading a meter never increments it.
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone

from .power import energy_wh
from .spans import Span, span_tokens

# Any of these strings in a ledger entry, meter or dashboard output
# is a fail under the EVAL.md cost rule.
MONEY_WORDS = ("gbp", "usd", "eur", "cents", "price", "£", "$", "€")


class LedgerError(RuntimeError):
    pass


def assert_no_money(obj) -> None:
    """Raise if any money string appears in the object."""
    text = json.dumps(obj, default=str).lower()
    for word in MONEY_WORDS:
        if word in text:
            raise LedgerError(f"money string {word!r} found in ledger output")


class CostLedger:
    def __init__(self, path: str):
        self.path = path
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self._lock = threading.Lock()
        self._seq = 0
        self._span_ids: set[str] = set()
        if os.path.exists(path):
            for entry in self.entries():
                self._seq = max(self._seq, entry["seq"])
                self._span_ids.add(entry["span_id"])

    def record_span(self, span: Span, avg_watts: float | None) -> dict:
        """Append one finished span to the ledger. Same span twice is refused."""
        with self._lock:
            return self._record_span_locked(span, avg_watts)

    def _record_span_locked(self, span: Span, avg_watts: float | None) -> dict:
        if span.span_id in self._span_ids:
            raise LedgerError(f"span {span.span_id} already recorded")
        if span.end_time_unix_nano == 0:
            raise LedgerError(f"span {span.name} is not finished")
        prompt, completion = span_tokens(span)
        wall_s = span.wall_seconds
        energy = energy_wh(avg_watts, wall_s) if avg_watts is not None else None
        seq = self._seq + 1  # advance only after a successful write
        entry = {
            "seq": seq,
            "span_id": span.span_id,
            "trace_id": span.trace_id,
            "name": span.name,
            "department": span.attributes.get("finops.department", "unknown"),
            "customer": span.attributes.get("finops.customer", "unknown"),
            "task_id": span.attributes.get("finops.task_id", ""),
            "model": span.attributes.get("llm.model", ""),
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "total_tokens": prompt + completion,
            "wall_ms": span.wall_ms,
            "wall_seconds": round(wall_s, 3),
            "avg_watts": avg_watts,
            "energy_wh": round(energy, 6) if energy is not None else None,
            "status_code": span.status_code,
            "ts": datetime.now(timezone.utc).isoformat(),
        }
        assert_no_money(entry)
        with open(self.path, "a") as f:
            f.write(json.dumps(entry, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())
        self._seq = seq
        self._span_ids.add(span.span_id)
        return entry

    def entries(self) -> list[dict]:
        if not os.path.exists(self.path):
            return []
        entries = []
        with open(self.path) as f:
            for lineno, line in enumerate(f, start=1):
                if not line.strip():
                    continue
                try:
                    entries.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise LedgerError(
                        "corrupt ledger line %d: %s" % (lineno, exc))
        return entries

    def aggregate_by_department(self) -> dict[str, dict]:
        return self._aggregate("department")

    def aggregate_by_customer(self) -> dict[str, dict]:
        return self._aggregate("customer")

    def _aggregate(self, key: str) -> dict[str, dict]:
        totals: dict[str, dict] = {}
        for entry in self.entries():
            group = entry[key]
            bucket = totals.setdefault(
                group,
                {
                    "spans": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                    "wall_seconds": 0.0,
                    "energy_wh": 0.0,
                },
            )
            bucket["spans"] += 1
            bucket["prompt_tokens"] += entry["prompt_tokens"]
            bucket["completion_tokens"] += entry["completion_tokens"]
            bucket["total_tokens"] += entry["total_tokens"]
            bucket["wall_seconds"] += entry["wall_seconds"]
            if entry["energy_wh"] is not None:
                bucket["energy_wh"] += entry["energy_wh"]
        for bucket in totals.values():
            bucket["wall_seconds"] = round(bucket["wall_seconds"], 3)
            bucket["energy_wh"] = round(bucket["energy_wh"], 6)
        return totals

    def billing_meters(self) -> dict[str, dict]:
        """Counters per customer. Counters only, no charge attached.

        Reading is idempotent: it derives from the ledger file and
        writes nothing.
        """
        meters = {}
        for customer, totals in self.aggregate_by_customer().items():
            meters[customer] = {
                "customer": customer,
                "spans": totals["spans"],
                "prompt_tokens": totals["prompt_tokens"],
                "completion_tokens": totals["completion_tokens"],
                "total_tokens": totals["total_tokens"],
                "wall_seconds": totals["wall_seconds"],
                "energy_wh": totals["energy_wh"],
                "billing_note": "counters only, no payment attached",
            }
        assert_no_money(meters)
        return meters
