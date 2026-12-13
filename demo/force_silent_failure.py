"""Forced silent failure: a degraded model response that still
returns HTTP 200.

Builds three consecutive degraded runs in code: every draft span
returns HTTP 200 with an empty output, and no send step runs. Each
run is graded with the reused P10 grader, and the three scores go
through the #14 threshold policy. The third consecutive sub-threshold
run fires an alert to the local alert log.

No model is called here: the failure is injected as spans, so the
trigger is deterministic and does not depend on model behaviour.
"""
from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
sys.path.insert(0, PROJECT)

from finops.alerter import AlertLog, AlertPolicy, span_failed  # noqa: E402
from finops.grader import grade_run  # noqa: E402
from finops.spans import Span, STATUS_ERROR, STATUS_OK  # noqa: E402

TICKETS = ("T1", "T2", "T3")


def degraded_spans(run_id: str) -> list[Span]:
    """Nine spans: lookups ok, drafts empty with HTTP 200, no sends."""
    spans = []
    for ticket in TICKETS:
        lookup = Span(name=f"lookup-{ticket}")
        lookup.set_attr("finops.action", f"lookup_order_{ticket}")
        lookup.set_attr("finops.task_id", ticket)
        lookup.set_attr("finops.output_chars", 42)
        lookup.set_attr("started_at_iso", "2026-11-24T14:00:00Z")
        lookup.finish(STATUS_OK)
        spans.append(lookup)
        draft = Span(name=f"draft-{ticket}")
        draft.set_attr("finops.action", f"draft_reply_{ticket}")
        draft.set_attr("finops.task_id", ticket)
        draft.set_attr("http.status_code", 200)
        draft.set_attr("finops.output_chars", 0)
        draft.set_attr("started_at_iso", "2026-11-24T14:00:00Z")
        draft.finish(STATUS_ERROR, "empty output with HTTP 200")
        spans.append(draft)
    return spans


def main() -> int:
    # Fresh alert log every run: the log is append-only, so a re-run
    # over a stale file would repeat old alerts with new seq numbers.
    for name in ("alerts.jsonl", "silent_failure_evidence.txt"):
        stale = os.path.join(HERE, name)
        if os.path.exists(stale):
            os.remove(stale)

    policy = AlertPolicy()
    history = []
    log = AlertLog(os.path.join(HERE, "alerts.jsonl"))
    lines = ["Forced silent failure demo"]
    for n in (1, 2, 3):
        run_id = f"run-degraded-2026-11-24-00{n}"
        spans = degraded_spans(run_id)
        grade = grade_run(spans, run_id, outcome="failure")
        history.append(grade)
        failed = sum(1 for s in spans if span_failed(s))
        lines.append(
            f"{run_id}: grade {grade['score']}, "
            f"failed spans {failed} of {len(spans)}, "
            f"forbidden {grade['forbidden_steps']}"
        )
        decision = policy.evaluate_scores(history)
        lines.append(f"  score policy after run {n}: {decision}")
        if decision["alert"]:
            entry = log.fire(decision, [g["run_id"] for g in history])
            lines.append(f"  ALERT FIRED: {json.dumps(entry, sort_keys=True)}")
    error_decision = policy.evaluate_error_rate(
        degraded_spans("run-degraded-2026-11-24-003"),
        "run-degraded-2026-11-24-003",
    )
    lines.append(f"Error-rate policy on a degraded run: {error_decision}")
    if error_decision["alert"]:
        entry = log.fire(
            error_decision, ["run-degraded-2026-11-24-003"]
        )
        lines.append(f"  ALERT FIRED: {json.dumps(entry, sort_keys=True)}")
    with open(os.path.join(HERE, "silent_failure_evidence.txt"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
