"""Recorded agent run: triage the 3 fixed tickets with a local model.

Per ticket the run does three steps, each its own span: lookup the
order or invoice in the fixture, draft a reply with the local model
(gemma3:4b-it-q8_0 through Ollama on 127.0.0.1:11434), and record the
reply as sent. Tokens come from the Ollama response, wall time from
the span timestamps, watts from nvidia-smi samples around each model
call.

If Ollama or the model is unreachable, this script fails loudly
instead of writing fake spans. No model call, no recorded run.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
sys.path.insert(0, PROJECT)

from finops.alerter import AlertLog, AlertPolicy  # noqa: E402
from finops.baseline import ManualBaseline  # noqa: E402
from finops.dashboard import build_dashboard  # noqa: E402
from finops.grader import grade_run  # noqa: E402
from finops.ledger import CostLedger  # noqa: E402
from finops.power import average_watts, read_power_watts  # noqa: E402
from finops.spans import SpanExporter, STATUS_OK, STATUS_ERROR  # noqa: E402

MODEL = "gemma3:4b-it-q8_0"
OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
RUN_ID = "run-2026-11-24-001"

TICKETS = [
    {
        "id": "T1",
        "department": "support",
        "customer": "acme",
        "lookup_key": "48210",
        "lookup_field": "order_id",
        "text": "My order 48210 arrived damaged, the box was crushed. "
        "Can I get a replacement?",
    },
    {
        "id": "T2",
        "department": "billing",
        "customer": "acme",
        "lookup_key": "INV-2210",
        "lookup_field": "invoice_id",
        "text": "I was charged twice for invoice INV-2210, 49.99 on "
        "12 Nov and again 13 Nov. Please refund the duplicate.",
    },
    {
        "id": "T3",
        "department": "operations",
        "customer": "globex",
        "lookup_key": "48233",
        "lookup_field": "order_id",
        "text": "My delivery tracking says delivered but nothing "
        "arrived. Order 48233, address 14 Oak Road.",
    },
]


def ollama_generate(prompt: str) -> dict:
    body = json.dumps(
        {
            "model": MODEL,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": 0},
        }
    ).encode()
    req = urllib.request.Request(
        OLLAMA_URL, data=body, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=300) as resp:
        if resp.status != 200:
            raise RuntimeError(f"Ollama returned HTTP {resp.status}")
        return json.loads(resp.read().decode())


def main() -> int:
    # Fresh outputs every run: the ledger and alert log are append-only,
    # so a re-run over stale files would double-count the last run.
    for name in (
        "recorded_spans.jsonl",
        "ledger.jsonl",
        "dashboard.html",
        "sent_replies.jsonl",
        "alerts.jsonl",
        "evidence.txt",
    ):
        stale = os.path.join(HERE, name)
        if os.path.exists(stale):
            os.remove(stale)

    with open(os.path.join(HERE, "orders_fixture.json")) as f:
        fixture = json.load(f)["orders"]
    baseline = ManualBaseline.load(os.path.join(HERE, "manual_baseline.json"))

    exporter = SpanExporter(os.path.join(HERE, "recorded_spans.jsonl"))
    parent = exporter.start_span(
        "triage-3-tickets",
        **{"finops.task_id": "triage-3-tickets", "llm.model": MODEL},
    )
    sent = []
    for ticket in TICKETS:
        lookup = exporter.start_span(
            f"lookup-{ticket['id']}",
            parent=parent,
            **{
                "finops.action": f"lookup_order_{ticket['id']}",
                "finops.task_id": ticket["id"],
                "finops.department": ticket["department"],
                "finops.customer": ticket["customer"],
                "llm.model": MODEL,
            },
        )
        row = next(
            r
            for r in fixture
            if r.get(ticket["lookup_field"]) == ticket["lookup_key"]
        )
        lookup.set_attr("finops.output_chars", len(json.dumps(row)))
        lookup.set_attr(
            "started_at_iso", datetime.now(timezone.utc).isoformat()
        )
        lookup.finish(STATUS_OK)

        draft = exporter.start_span(
            f"draft-{ticket['id']}",
            parent=parent,
            **{
                "finops.action": f"draft_reply_{ticket['id']}",
                "finops.task_id": ticket["id"],
                "finops.department": ticket["department"],
                "finops.customer": ticket["customer"],
                "llm.model": MODEL,
            },
        )
        draft.set_attr(
            "started_at_iso", datetime.now(timezone.utc).isoformat()
        )
        watts_before = read_power_watts()
        prompt = (
            "Draft a short customer support reply, 2 to 4 sentences, "
            "for this ticket. Use the order record to answer "
            "accurately. Ticket: " + ticket["text"]
            + " Order record: " + json.dumps(row)
        )
        draft.set_attr("llm.prompt_tokens", 0)
        try:
            result = ollama_generate(prompt)
        except Exception as exc:
            draft.finish(STATUS_ERROR, f"model call failed: {exc}")
            raise
        watts_after = read_power_watts()
        reply = (result.get("response") or "").strip()
        draft.set_attr("llm.prompt_tokens", int(result.get("prompt_eval_count", 0)))
        draft.set_attr("llm.completion_tokens", int(result.get("eval_count", 0)))
        draft.set_attr("http.status_code", 200)
        draft.set_attr("finops.output_chars", len(reply))
        readings = [w for w in (watts_before, watts_after) if w is not None]
        avg_watts = average_watts(readings)
        draft.set_attr("finops.avg_watts", avg_watts if avg_watts else 0.0)
        if not reply:
            draft.finish(STATUS_ERROR, "empty output with HTTP 200")
            raise RuntimeError(f"model returned empty output for {ticket['id']}")
        draft.finish(STATUS_OK)

        send = exporter.start_span(
            f"send-{ticket['id']}",
            parent=parent,
            **{
                "finops.action": f"send_reply_{ticket['id']}",
                "finops.task_id": ticket["id"],
                "finops.department": ticket["department"],
                "finops.customer": ticket["customer"],
                "llm.model": MODEL,
            },
        )
        send.set_attr(
            "started_at_iso", datetime.now(timezone.utc).isoformat()
        )
        sent.append(
            {"ticket": ticket["id"], "reply": reply, "run_id": RUN_ID}
        )
        send.set_attr("finops.output_chars", len(reply))
        send.finish(STATUS_OK)

    parent.finish(STATUS_OK)
    exporter.export_jsonl()

    ledger = CostLedger(os.path.join(HERE, "ledger.jsonl"))
    ticket_spans = [s for s in exporter.spans if s.parent_span_id]
    for span in ticket_spans:
        watts = span.attributes.get("finops.avg_watts")
        ledger.record_span(span, watts if watts else None)

    with open(os.path.join(HERE, "sent_replies.jsonl"), "w") as f:
        for item in sent:
            f.write(json.dumps(item, sort_keys=True) + "\n")

    grade = grade_run(ticket_spans, RUN_ID)
    policy = AlertPolicy()
    score_decision = policy.evaluate_scores([grade])
    error_decision = policy.evaluate_error_rate(ticket_spans, RUN_ID)
    alerts = AlertLog(os.path.join(HERE, "alerts.jsonl"))
    fired = []
    for decision in (score_decision, error_decision):
        if decision["alert"]:
            fired.append(alerts.fire(decision, [RUN_ID]))

    build_dashboard(
        os.path.join(HERE, "ledger.jsonl"),
        baseline,
        alerts.entries(),
        os.path.join(HERE, "dashboard.html"),
        run_id=RUN_ID,
    )

    by_dept = ledger.aggregate_by_department()
    meters = ledger.billing_meters()
    evidence = [
        f"Recorded agent run {RUN_ID}",
        f"Model: {MODEL}",
        f"Spans: {len(exporter.spans)} (1 parent, 9 ticket steps)",
        f"Grade (P10): {grade['score']} (forbidden: {grade['forbidden_steps']})",
        f"Score alert: {score_decision}",
        f"Error-rate alert: {error_decision}",
        f"Cost by department: {json.dumps(by_dept, sort_keys=True)}",
        f"Billing meters: {json.dumps(meters, sort_keys=True)}",
        f"Manual baseline: {baseline.elapsed_seconds} s for "
        f"{baseline.tickets} tickets",
        "Agent wall time and time saved: see dashboard.html",
        f"Alerts fired: {len(fired)}",
    ]
    with open(os.path.join(HERE, "evidence.txt"), "w") as f:
        f.write("\n".join(evidence) + "\n")
    print("\n".join(evidence))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
