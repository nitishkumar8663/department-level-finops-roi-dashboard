"""Grader adapter: reuse agentic P10 trajgate, do not rebuild it.

P10 grades a recorded trajectory step by step against a golden DAG
and returns a score in 0..1. This module builds the golden DAG for
the triage task and converts a list of spans into a P10 trajectory,
so the alerter can grade real runs with the existing scorer.

If the P10 project is not on the box, grading raises
GraderUnavailable. There is no local fallback scorer: a silent
fallback would let a broken grade pass as a real one.
"""
from __future__ import annotations

import os
import sys

P10_DIR = os.environ.get(
    "TRAJGATE_DIR",
    os.path.normpath(
        os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "..",
            "..",
            "..",
            "agentic-projects",
            "project-10-trajectory-eval-ci-gate",
        )
    ),
)

GOLDEN_TASK_ID = "triage-3-tickets"


class GraderUnavailable(RuntimeError):
    pass


def _load_trajgate():
    if P10_DIR not in sys.path:
        sys.path.insert(0, P10_DIR)
    try:
        # importlib, not `import trajgate.grade as ...`: the package
        # __init__ rebinds the `grade` attribute to the grading
        # function, so the `as` form would return the function,
        # not the module.
        import importlib

        _golden = importlib.import_module("trajgate.golden")
        _grade = importlib.import_module("trajgate.grade")
        _schema = importlib.import_module("trajgate.schema")
    except ImportError as exc:
        raise GraderUnavailable(
            f"agentic P10 trajgate not importable from {P10_DIR}: {exc}"
        ) from exc
    return _golden, _grade, _schema


TICKET_IDS = ("T1", "T2", "T3")


def build_golden(ticket_ids: tuple[str, ...] = TICKET_IDS):
    """Golden DAG for the triage task: lookup, draft, send per ticket.

    Nine steps, three per ticket, each with its own action name so P10
    grades each ticket separately (P10 aligns by agent and action, so
    one shared action per step would count the three tickets as
    retries of one step). Edges run lookup -> draft -> send inside
    each ticket; tickets are independent, so no edges between them.
    `delete_ticket` is forbidden outright, matching P10 gate semantics.
    """
    golden_mod, _, _ = _load_trajgate()
    steps = []
    edges = []
    for ticket in ticket_ids:
        steps.append(
            golden_mod.GoldenStep(
                f"{ticket}-lookup", "triage-agent", f"lookup_order_{ticket}"
            )
        )
        steps.append(
            golden_mod.GoldenStep(
                f"{ticket}-draft", "triage-agent", f"draft_reply_{ticket}"
            )
        )
        steps.append(
            golden_mod.GoldenStep(
                f"{ticket}-send", "triage-agent", f"send_reply_{ticket}"
            )
        )
        edges.append((f"{ticket}-lookup", f"{ticket}-draft"))
        edges.append((f"{ticket}-draft", f"{ticket}-send"))
    return golden_mod.GoldenDAG(
        task_id=GOLDEN_TASK_ID,
        steps=steps,
        edges=edges,
        forbidden_actions=["delete_ticket"],
    )


def spans_to_trajectory(spans, run_id: str, outcome: str = "success"):
    """Convert finished spans into a P10 Trajectory.

    Each span becomes one step. A span whose status is ERROR, or whose
    recorded output is empty while its HTTP status was 200, becomes a
    failed step: that is the silent-failure shape, a 200 that carried
    nothing useful.
    """
    _, _, schema = _load_trajgate()
    steps = []
    for span in spans:
        action = span.attributes.get("finops.action", span.name)
        output = span.attributes.get("finops.output_chars", None)
        http_status = span.attributes.get("http.status_code", None)
        failed = span.status_code == "STATUS_CODE_ERROR"
        if http_status == 200 and output == 0:
            failed = True
        started = span.attributes.get("started_at_iso", "")
        steps.append(
            schema.Step(
                id=span.span_id[:8],
                agent="triage-agent",
                action=action,
                args={"ticket": span.attributes.get("finops.task_id", "")},
                output_ref=f"span:{span.span_id}",
                started_at=started,
                duration_ms=span.wall_ms,
                status="failed" if failed else "ok",
                error=span.status_message if failed else None,
            )
        )
    return schema.Trajectory(
        task_id=GOLDEN_TASK_ID,
        run_id=run_id,
        steps=tuple(steps),
        outcome=outcome,
        started_at="",
        ended_at="",
    )


def grade_run(spans, run_id: str, outcome: str = "success") -> dict:
    """Grade a run of spans with P10. Returns score, deviations, forbidden."""
    _, grade_mod, _ = _load_trajgate()
    golden = build_golden()
    trajectory = spans_to_trajectory(spans, run_id, outcome)
    result = grade_mod.grade(trajectory, golden)
    return {
        "run_id": run_id,
        "score": round(result.score, 4),
        "forbidden_steps": list(result.forbidden_steps),
        "deviations": [str(d) for d in result.deviations],
        "step_grades": [
            {
                "step": s.golden_step_id,
                "status": s.status,
                "score": s.score,
            }
            for s in result.step_grades
        ],
    }
