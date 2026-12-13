#!/usr/bin/env python3
"""Check executors for the project-09 eval (FinOps and ROI Dashboard).

One executor per check type. generate.py uses these to verify Ember's
ground truth at generation time; the frozen score.py uses the same
functions to score the set, so verification and scoring can never drift
apart. Stdlib only.

Check types (in a case's expected.check):
  spans      OTel span exporter: ids, parent links, token attrs, OTLP
             shape, JSONL round trip (attributes survive, events do not).
  ledger     cost-attribution ledger: seq numbers, department/customer
             totals, idempotent meters, duplicate rejection, the cost
             rule (any money string is a fail).
  power      nvidia-smi parse (live, on the box) and energy_wh /
             average_watts arithmetic.
  grader     P10 grader adapter: perfect / degraded / forbidden
             trajectories built from spans.
  alerter    threshold policy: score streaks, streak reset, forbidden
             step, error-rate rule, silent-failure shape, alert log.
  dashboard  static HTML dashboard: totals recomputed from the ledger,
             time-saved row, billing-counters-only statement, no money
             strings, no external resources.

Project code is imported from the project path passed to each runner;
nothing here hard-codes box paths.
"""

import html
import json
import math
import os
import re
import sys
import tempfile

HEX32 = re.compile(r"^[0-9a-f]{32}$")
HEX16 = re.compile(r"^[0-9a-f]{16}$")


def project_on_path(project_path):
    """Put the project root on sys.path so finops imports."""
    root = os.path.abspath(project_path)
    if root not in sys.path:
        sys.path.insert(0, root)
    return root


def _fmt(value, places=2):
    if isinstance(value, float):
        return "%.*f" % (places, value)
    return str(value)


def _close(a, b, places=6):
    if a is None or b is None:
        return a is b
    return round(float(a), places) == round(float(b), places)


# ------------------------------------------------------------ span specs

def _build_span(spec, by_name):
    """Build a finops Span from a case spec.

    spec: {name, attrs, parent (name or null), finish (ok|error|
    unfinished), message, start_ns, end_ns}. Explicit start_ns/end_ns
    set the times directly (status from finish); otherwise finish()
    stamps end_time to now.
    """
    from finops.spans import STATUS_ERROR, STATUS_OK, Span

    span = Span(name=spec["name"])
    for key, value in (spec.get("attrs") or {}).items():
        span.set_attr(key, value)
    parent_name = spec.get("parent")
    if parent_name:
        parent = by_name[parent_name]
        span.parent_span_id = parent.span_id
        span.trace_id = parent.trace_id
    for event in spec.get("events") or []:
        span.add_event(event.get("name", "event"),
                       event.get("attrs") or {})
    finish = spec.get("finish", "ok")
    status = STATUS_ERROR if finish == "error" else STATUS_OK
    if "start_ns" in spec:
        span.start_time_unix_nano = int(spec["start_ns"])
    if "end_ns" in spec:
        span.end_time_unix_nano = int(spec["end_ns"])
        span.status_code = status
        span.status_message = spec.get("message", "")
    elif finish != "unfinished":
        span.finish(status, spec.get("message", ""))
    by_name[spec["name"]] = span
    return span


def _build_spans(specs):
    by_name = {}
    spans = [_build_span(s, by_name) for s in specs]
    return spans, by_name


def _ledger_span(spec):
    """Build a finished span for ledger/dashboard cases with fixed
    wall time: {name, department?, customer?, prompt, completion,
    wall_ms, watts?, task_id?, model?}."""
    from finops.spans import STATUS_OK

    span = _build_span({
        "name": spec["name"],
        "attrs": {},
        "finish": "ok",
    }, {})
    if "department" in spec:
        span.set_attr("finops.department", spec["department"])
    if "customer" in spec:
        span.set_attr("finops.customer", spec["customer"])
    span.set_attr("finops.task_id",
                  spec.get("task_id", spec["name"]))
    span.set_attr("llm.prompt_tokens", spec.get("prompt", 0))
    span.set_attr("llm.completion_tokens", spec.get("completion", 0))
    if "model" in spec:
        span.set_attr("llm.model", spec["model"])
    span.start_time_unix_nano = 1_000_000_000_000_000_000
    if spec.get("unfinished"):
        # Leave end_time_unix_nano at 0: the ledger must reject it.
        span.end_time_unix_nano = 0
    else:
        span.end_time_unix_nano = (
            1_000_000_000_000_000_000
            + int(spec.get("wall_ms", 100)) * 1_000_000
        )
    span.status_code = STATUS_OK
    return span


# ----------------------------------------------------------------- spans

def run_spans_case(project_path, case):
    """Run one span-exporter scenario. Returns (passed, detail, record)."""
    project_on_path(project_path)
    from finops.spans import (SERVICE_NAME, SpanExporter,
                              load_spans_jsonl, span_tokens)

    spec = case["input"]
    expected = case["expected"]
    problems = []
    spans, by_name = _build_spans(spec.get("spans", []))
    loaded = spans
    if spec.get("export"):
        with tempfile.TemporaryDirectory(prefix="spans-eval-") as tmp:
            path = os.path.join(tmp, "spans.jsonl")
            exporter = SpanExporter(path)
            exporter.spans = list(spans)
            exporter.export_jsonl()
            loaded = load_spans_jsonl(path)
    by_loaded = {s.name: s for s in loaded}

    if "count" in expected and len(loaded) != expected["count"]:
        problems.append("loaded %d spans, expected %d"
                        % (len(loaded), expected["count"]))
    if expected.get("hex_ids"):
        for span in loaded:
            if not HEX32.match(span.trace_id):
                problems.append("trace_id %r is not 32 lowercase hex"
                                % span.trace_id)
            if not HEX16.match(span.span_id):
                problems.append("span_id %r is not 16 lowercase hex"
                                % span.span_id)
    if "trace_ids_equal" in expected:
        ids = {s.trace_id for s in loaded}
        equal = len(ids) == 1
        if equal != expected["trace_ids_equal"]:
            problems.append("trace ids equal is %r, expected %r"
                            % (equal, expected["trace_ids_equal"]))
    if expected.get("end_ge_start"):
        for span in loaded:
            if span.end_time_unix_nano and \
                    span.end_time_unix_nano < span.start_time_unix_nano:
                problems.append("span %r ends before it starts"
                                % span.name)
    if "parent_links" in expected:
        for child_name, parent_name in expected["parent_links"]:
            child = by_loaded.get(child_name)
            parent = by_loaded.get(parent_name)
            if child is None or parent is None:
                problems.append("parent link %r -> %r names a missing span"
                                % (child_name, parent_name))
            elif child.parent_span_id != parent.span_id:
                problems.append("span %r parent is %r, expected %r"
                                % (child_name, child.parent_span_id,
                                   parent.span_id))
            elif child.trace_id != parent.trace_id:
                problems.append("span %r trace differs from its parent"
                                % child_name)
    if "token_values" in expected:
        for name, want in expected["token_values"].items():
            got = span_tokens(by_loaded[name])
            if list(got) != list(want):
                problems.append("span %r tokens %r, expected %r"
                                % (name, got, want))
    if "token_defaults" in expected:
        for name in expected["token_defaults"]:
            got = span_tokens(by_loaded[name])
            if got != (0, 0):
                problems.append("span %r tokens %r, expected (0, 0)"
                                % (name, got))
    if "service_name" in expected:
        resource = spans[0].to_resource_dict()
        attrs = resource["resource"]["attributes"]
        want = {"key": "service.name",
                "value": {"stringValue": expected["service_name"]}}
        if want not in attrs:
            problems.append("resource attributes lack service.name %r"
                            % expected["service_name"])
        if SERVICE_NAME != expected["service_name"]:
            problems.append("SERVICE_NAME is %r" % SERVICE_NAME)
    if "otlp_names" in expected:
        got = [s.to_otlp_dict()["name"] for s in spans]
        if got != list(expected["otlp_names"]):
            problems.append("otlp names %r, expected %r"
                            % (got, expected["otlp_names"]))
    if "statuses" in expected:
        for name, want in expected["statuses"].items():
            if by_loaded[name].status_code != want:
                problems.append("span %r status %r, expected %r"
                                % (name, by_loaded[name].status_code, want))
    if "attrs" in expected:
        for name, want_attrs in expected["attrs"].items():
            for key, want in want_attrs.items():
                got = by_loaded[name].attributes.get(key, "<missing>")
                if got != want:
                    problems.append("span %r attr %r is %r, expected %r"
                                    % (name, key, got, want))
    if spec.get("export") and expected.get("round_trip"):
        for span in spans:
            other = by_loaded.get(span.name)
            if other is None:
                problems.append("span %r lost in round trip" % span.name)
            elif other.attributes != span.attributes:
                problems.append("span %r attributes changed in round trip"
                                % span.name)
    if "events_after_round_trip" in expected:
        for name, want in expected["events_after_round_trip"].items():
            got = len(by_loaded[name].events)
            if got != want:
                problems.append("span %r has %d events after round trip, "
                                "expected %d" % (name, got, want))
    detail = "; ".join(problems) if problems else "ok"
    return (not problems, detail,
            {"loaded": [s.name for s in loaded]})


# ---------------------------------------------------------------- ledger

def run_ledger_case(project_path, case):
    """Run one ledger scenario. Returns (passed, detail, record)."""
    project_on_path(project_path)
    from finops.ledger import MONEY_WORDS, CostLedger, LedgerError

    spec = case["input"]
    expected = case["expected"]
    problems = []
    with tempfile.TemporaryDirectory(prefix="ledger-eval-") as tmp:
        path = os.path.join(tmp, "ledger.jsonl")
        ledger = CostLedger(path)
        money_raised = False
        unfinished_raised = False
        built = []
        for span_spec in spec.get("spans", []):
            span = _ledger_span(span_spec)
            built.append(span)
            watts = span_spec.get("watts", 50.0)
            try:
                ledger.record_span(span, watts)
            except LedgerError:
                if span_spec.get("unfinished"):
                    unfinished_raised = True
                else:
                    money_raised = True
                break
        entries = ledger.entries()
        if "seqs" in expected:
            got = [e["seq"] for e in entries]
            if got != list(expected["seqs"]):
                problems.append("seqs %r, expected %r"
                                % (got, expected["seqs"]))
        if "dept_totals" in expected:
            by_dept = ledger.aggregate_by_department()
            for dept, want in expected["dept_totals"].items():
                got = by_dept.get(dept)
                if got is None:
                    problems.append("no department %r in aggregates" % dept)
                    continue
                for key, want_v in want.items():
                    if key in ("wall_seconds", "energy_wh"):
                        if not _close(got[key], want_v):
                            problems.append(
                                "dept %r %s is %r, expected %r"
                                % (dept, key, got[key], want_v))
                    elif got[key] != want_v:
                        problems.append("dept %r %s is %r, expected %r"
                                        % (dept, key, got[key], want_v))
        if "customer_totals" in expected:
            by_cust = ledger.aggregate_by_customer()
            for cust, want in expected["customer_totals"].items():
                got = by_cust.get(cust)
                if got is None:
                    problems.append("no customer %r in aggregates" % cust)
                    continue
                for key, want_v in want.items():
                    if key in ("wall_seconds", "energy_wh"):
                        if not _close(got[key], want_v):
                            problems.append(
                                "customer %r %s is %r, expected %r"
                                % (cust, key, got[key], want_v))
                    elif got[key] != want_v:
                        problems.append("customer %r %s is %r, expected %r"
                                        % (cust, key, got[key], want_v))
        if "meters" in expected:
            meters = ledger.billing_meters()
            for cust, want in expected["meters"].items():
                got = meters.get(cust)
                if got is None:
                    problems.append("no meter for customer %r" % cust)
                    continue
                for key, want_v in want.items():
                    if key in ("wall_seconds", "energy_wh"):
                        if not _close(got[key], want_v):
                            problems.append("meter %r %s is %r, expected %r"
                                            % (cust, key, got[key], want_v))
                    elif got[key] != want_v:
                        problems.append("meter %r %s is %r, expected %r"
                                        % (cust, key, got[key], want_v))
                if got.get("billing_note") != \
                        "counters only, no payment attached":
                    problems.append("meter %r billing_note is %r"
                                    % (cust, got.get("billing_note")))
        if expected.get("meters_idempotent"):
            first = ledger.billing_meters()
            second = ledger.billing_meters()
            if first != second:
                problems.append("meter read changed between reads")
            if len(ledger.entries()) != len(entries):
                problems.append("meter read added ledger entries")
        if expected.get("no_money"):
            blob = (json.dumps(entries) + json.dumps(
                ledger.billing_meters())).lower()
            for word in MONEY_WORDS:
                if word in blob:
                    problems.append("money string %r in ledger output"
                                    % word)
        if "energy_none" in expected:
            by_name = {e["name"]: e for e in entries}
            for name in expected["energy_none"]:
                if by_name[name]["energy_wh"] is not None:
                    problems.append("span %r energy is %r, expected None"
                                    % (name, by_name[name]["energy_wh"]))
        if "unknown_department" in expected:
            by_name = {e["name"]: e for e in entries}
            for name in expected["unknown_department"]:
                if by_name[name]["department"] != "unknown":
                    problems.append("span %r department is %r, expected "
                                    "'unknown'"
                                    % (name, by_name[name]["department"]))
        if "unknown_customer" in expected:
            by_name = {e["name"]: e for e in entries}
            for name in expected["unknown_customer"]:
                if by_name[name]["customer"] != "unknown":
                    problems.append("span %r customer is %r, expected "
                                    "'unknown'"
                                    % (name, by_name[name]["customer"]))
        if "replay_seqs" in expected:
            reopened = CostLedger(path)
            got = [e["seq"] for e in reopened.entries()]
            if got != list(expected["replay_seqs"]):
                problems.append("replay seqs %r, expected %r"
                                % (got, expected["replay_seqs"]))
        if expected.get("duplicate_rejected"):
            if not built:
                problems.append("duplicate case has no spans to repeat")
            else:
                try:
                    # Same Span object (same span_id) recorded twice.
                    ledger.record_span(built[0], spec["spans"][0].get(
                        "watts", 50.0))
                    problems.append("recording the same span twice was "
                                    "accepted")
                except LedgerError:
                    pass
        if expected.get("money_rejected") and not money_raised:
            problems.append("money string was accepted, expected rejection")
        if expected.get("money_rejected") is False and money_raised:
            problems.append("a span was rejected for money unexpectedly")
        if expected.get("unfinished_rejected") and not unfinished_raised:
            problems.append("unfinished span was accepted, expected "
                            "rejection")
    detail = "; ".join(problems) if problems else "ok"
    return (not problems, detail, {"entries": len(entries)})


# ----------------------------------------------------------------- power

def run_power_case(project_path, case):
    """Run one power/energy scenario. Returns (passed, detail, record)."""
    project_on_path(project_path)
    from finops.power import (average_watts, energy_wh, read_power_watts,
                              sample_power_watts)

    spec = case["input"]
    expected = case["expected"]
    problems = []
    record = {}
    if "energy_calls" in spec:
        got = [energy_wh(w, s) for w, s in spec["energy_calls"]]
        record["energy"] = got
        if "energy" in expected:
            for i, (g, w) in enumerate(zip(got, expected["energy"])):
                if not math.isclose(g, w, rel_tol=1e-9, abs_tol=1e-12):
                    problems.append("energy call %d is %r, expected %r"
                                    % (i, g, w))
    if "average" in spec:
        got = average_watts(list(spec["average"]))
        record["average"] = got
        if "average" in expected:
            if not math.isclose(got, expected["average"], rel_tol=1e-9,
                                abs_tol=1e-12):
                problems.append("average is %r, expected %r"
                                % (got, expected["average"]))
        if expected.get("average_is_none") and got is not None:
            problems.append("average is %r, expected None" % got)
    if spec.get("live"):
        watts = read_power_watts()
        record["live_watts"] = watts
        if expected.get("live_in_range"):
            if watts is None:
                problems.append("nvidia-smi gave no reading on the box")
            elif not isinstance(watts, float) or \
                    not (0 < watts <= 1000):
                problems.append("live watts %r not a float in (0, 1000]"
                                % watts)
        if expected.get("live_samples"):
            readings = sample_power_watts(int(spec.get("samples", 3)))
            record["live_samples"] = readings
            if not readings:
                problems.append("sample_power_watts returned no readings")
            for value in readings:
                if not (0 < value <= 1000):
                    problems.append("sample watts %r out of (0, 1000]"
                                    % value)
    detail = "; ".join(problems) if problems else "ok"
    return (not problems, detail, record)


# ---------------------------------------------------------------- grader

def _grader_span(spec):
    from finops.spans import STATUS_ERROR, STATUS_OK

    span = _build_span({
        "name": spec["name"],
        "attrs": {},
        "finish": "error" if spec.get("status") == "error" else "ok",
        "message": spec.get("message", ""),
    }, {})
    span.set_attr("finops.action", spec["action"])
    span.set_attr("finops.task_id", spec.get("task_id", ""))
    if "output_chars" in spec:
        span.set_attr("finops.output_chars", spec["output_chars"])
    if "http" in spec:
        span.set_attr("http.status_code", spec["http"])
    span.set_attr("started_at_iso", "2026-11-24T14:00:00Z")
    return span


def run_grader_case(project_path, case):
    """Run one grader scenario. Returns (passed, detail, record)."""
    project_on_path(project_path)
    from finops.grader import grade_run

    spec = case["input"]
    expected = case["expected"]
    problems = []
    spans = [_grader_span(s) for s in spec.get("spans", [])]
    result = grade_run(spans, spec.get("run_id", "run-eval"))
    score = result["score"]
    record = {"score": score,
              "forbidden_steps": result["forbidden_steps"],
              "step_count": len(result["step_grades"])}
    if "score" in expected and score != expected["score"]:
        problems.append("score %r, expected %r" % (score, expected["score"]))
    for key, op in (("score_lt", lambda a, b: a < b),
                    ("score_gt", lambda a, b: a > b),
                    ("score_gte", lambda a, b: a >= b),
                    ("score_lte", lambda a, b: a <= b)):
        if key in expected and not op(score, expected[key]):
            problems.append("score %r fails %s %r"
                            % (score, key, expected[key]))
    if expected.get("forbidden_empty") and result["forbidden_steps"]:
        problems.append("forbidden_steps %r, expected empty"
                        % result["forbidden_steps"])
    if expected.get("forbidden_nonempty") and not result["forbidden_steps"]:
        problems.append("forbidden_steps empty, expected non-empty")
    if "step_count" in expected and \
            len(result["step_grades"]) != expected["step_count"]:
        problems.append("step_grades has %d entries, expected %d"
                        % (len(result["step_grades"]),
                           expected["step_count"]))
    detail = "; ".join(problems) if problems else "ok"
    return (not problems, detail, record)


# --------------------------------------------------------------- alerter

def _alert_span(spec):
    from finops.spans import STATUS_ERROR, STATUS_OK

    span = _build_span({
        "name": spec.get("name", "draft-T1"),
        "attrs": {},
        "finish": "error" if spec.get("error") else "ok",
        "message": "boom" if spec.get("error") else "",
    }, {})
    if "http" in spec:
        span.set_attr("http.status_code", spec["http"])
    if "output_chars" in spec:
        span.set_attr("finops.output_chars", spec["output_chars"])
    return span


def run_alerter_case(project_path, case):
    """Run one alerter scenario. Returns (passed, detail, record)."""
    project_on_path(project_path)
    from finops.alerter import AlertLog, AlertPolicy

    spec = case["input"]
    expected = case["expected"]
    problems = []
    policy = AlertPolicy()
    record = {}
    decision = None
    if "history" in spec:
        decision = policy.evaluate_scores(spec["history"])
        record["scores"] = decision
        if "alert" in expected and decision["alert"] != expected["alert"]:
            problems.append("scores alert is %r, expected %r"
                            % (decision["alert"], expected["alert"]))
        if "rule" in expected and decision["rule"] != expected["rule"]:
            problems.append("scores rule is %r, expected %r"
                            % (decision["rule"], expected["rule"]))
        if "streak" in expected and decision["streak"] != expected["streak"]:
            problems.append("streak is %r, expected %r"
                            % (decision["streak"], expected["streak"]))
        if "reason_contains" in expected and \
                expected["reason_contains"] not in decision["reason"]:
            problems.append("scores reason %r lacks %r"
                            % (decision["reason"],
                               expected["reason_contains"]))
    if "error_spans" in spec:
        spans = [_alert_span(s) for s in spec["error_spans"]]
        err = policy.evaluate_error_rate(
            spans, spec.get("window_run_id", "run-x"))
        record["error_rate"] = err
        if decision is None:
            decision = err
        if "error_alert" in expected and \
                err["alert"] != expected["error_alert"]:
            problems.append("error-rate alert is %r, expected %r"
                            % (err["alert"], expected["error_alert"]))
        if "error_rule" in expected and err["rule"] != expected["error_rule"]:
            problems.append("error-rate rule is %r, expected %r"
                            % (err["rule"], expected["error_rule"]))
        if "error_rate" in expected and \
                not math.isclose(err["error_rate"], expected["error_rate"],
                                rel_tol=1e-9, abs_tol=1e-12):
            problems.append("error rate %r, expected %r"
                            % (err["error_rate"], expected["error_rate"]))
        if "error_reason_contains" in expected and \
                expected["error_reason_contains"] not in err["reason"]:
            problems.append("error-rate reason %r lacks %r"
                            % (err["reason"],
                               expected["error_reason_contains"]))
    if spec.get("fire_log"):
        if decision is None:
            problems.append("fire_log with no decision to log")
        else:
            with tempfile.TemporaryDirectory(prefix="alerts-eval-") as tmp:
                path = os.path.join(tmp, "alerts.jsonl")
                log = AlertLog(path)
                entry = log.fire(decision, spec.get("log_run_ids", []))
                record["log_entry"] = entry
                want_log = expected.get("log", {})
                if "seq" in want_log and entry["seq"] != want_log["seq"]:
                    problems.append("log seq %r, expected %r"
                                    % (entry["seq"], want_log["seq"]))
                if "run_ids" in want_log and \
                        entry["run_ids"] != list(want_log["run_ids"]):
                    problems.append("log run_ids %r, expected %r"
                                    % (entry["run_ids"], want_log["run_ids"]))
                if want_log.get("has_ts") and not entry.get("ts"):
                    problems.append("log entry has no timestamp")
                if "reason" in want_log and \
                        entry["reason"] != want_log["reason"]:
                    problems.append("log reason %r, expected %r"
                                    % (entry["reason"], want_log["reason"]))
                if "rule" in want_log and \
                        entry["rule"] != want_log["rule"]:
                    problems.append("log rule %r, expected %r"
                                    % (entry["rule"], want_log["rule"]))
                if len(log.entries()) != 1:
                    problems.append("log holds %d entries, expected 1"
                                    % len(log.entries()))
    detail = "; ".join(problems) if problems else "ok"
    return (not problems, detail, record)


# -------------------------------------------------------------- dashboard

def _baseline(seconds):
    from finops.baseline import ManualBaseline

    return ManualBaseline(
        task="Triage 3 support tickets by hand",
        tickets=3,
        elapsed_seconds=float(seconds),
        measured_at="2026-11-24T14:13:17.746Z",
        method="Builder performed each lookup in the orders fixture "
               "and typed each reply as a separate step.",
        limitation="Builder is an AI session; reported time saved is "
                   "a lower bound.",
    )


def run_dashboard_case(project_path, case):
    """Run one dashboard scenario. Returns (passed, detail, record)."""
    project_on_path(project_path)
    from finops.baseline import time_saved_seconds
    from finops.dashboard import build_dashboard
    from finops.ledger import MONEY_WORDS, CostLedger, LedgerError

    spec = case["input"]
    expected = case["expected"]
    problems = []
    record = {}
    if "time_saved" in spec:
        ts = spec["time_saved"]
        got = time_saved_seconds(_baseline(ts["baseline"]),
                                 ts["agent"])
        record["time_saved"] = got
        want = expected.get("time_saved", {})
        for key, want_v in want.items():
            if got.get(key) != want_v:
                problems.append("time_saved %s is %r, expected %r"
                                % (key, got.get(key), want_v))
        detail = "; ".join(problems) if problems else "ok"
        return (not problems, detail, record)

    with tempfile.TemporaryDirectory(prefix="dashboard-eval-") as tmp:
        ledger_path = os.path.join(tmp, "ledger.jsonl")
        out_path = os.path.join(tmp, "dashboard.html")
        baseline = _baseline(spec.get("baseline_seconds", 17.75))
        build_error = None
        try:
            ledger = CostLedger(ledger_path)
            for span_spec in spec.get("spans", []):
                ledger.record_span(
                    _ledger_span(span_spec),
                    span_spec.get("watts", 50.0))
            build_dashboard(ledger_path, baseline,
                            spec.get("alerts", []), out_path,
                            run_id=spec.get("run_id", "run-eval"))
        except (LedgerError, ValueError) as exc:
            build_error = "%s: %s" % (type(exc).__name__, exc)
        if expected.get("expect_error"):
            if build_error is None:
                problems.append("dashboard build succeeded, expected a "
                                "%s error" % expected["expect_error"])
            elif "money" not in build_error.lower():
                problems.append("build error %r is not a money error"
                                % build_error)
            detail = "; ".join(problems) if problems else "ok"
            return (not problems, detail, {"build_error": build_error})
        if build_error is not None:
            problems.append("dashboard build raised %s" % build_error)
            detail = "; ".join(problems)
            return (False, detail, {"build_error": build_error})
        with open(out_path) as handle:
            page = handle.read()
        record["page_bytes"] = len(page)
        ledger = CostLedger(ledger_path)
        by_dept = ledger.aggregate_by_department()
        meters = ledger.billing_meters()
        entries = ledger.entries()
        agent_wall = sum(e["wall_seconds"] for e in entries)
        saved = time_saved_seconds(baseline, agent_wall)
        agent_fmt = _fmt(saved["agent_seconds"])
        total_tokens = sum(e["total_tokens"] for e in entries)
        total_energy = sum(e["energy_wh"] or 0.0 for e in entries)
        if "time_row" in expected:
            row = "<td>%s</td><td>%s</td><td>%s</td><td>%s</td>" % (
                _fmt(saved["manual_seconds"]), agent_fmt,
                _fmt(saved["saved_seconds"]), _fmt(saved["ratio"]))
            if row not in page:
                problems.append("time-saved row %r not in page" % row)
            if list(expected["time_row"]) != [
                    _fmt(saved["manual_seconds"]), agent_fmt,
                    _fmt(saved["saved_seconds"]), _fmt(saved["ratio"])]:
                problems.append("expected time_row %r does not match the "
                                "recomputed row"
                                % (expected["time_row"],))
        if "total_row" in expected:
            row = "<td><b>%d</b></td><td><b>%d</b></td><td><b>%s</b></td>" \
                  "<td><b>%s</b></td>" % (
                      len(entries), total_tokens, agent_fmt,
                      _fmt(total_energy, 6))
            if row not in page:
                problems.append("total row %r not in page" % row)
            want = expected["total_row"]
            if want.get("spans") is not None and \
                    want["spans"] != len(entries):
                problems.append("expected total spans %r, recomputed %d"
                                % (want["spans"], len(entries)))
            if want.get("tokens") is not None and \
                    want["tokens"] != total_tokens:
                problems.append("expected total tokens %r, recomputed %d"
                                % (want["tokens"], total_tokens))
            if want.get("agent") is not None and want["agent"] != agent_fmt:
                problems.append("expected total agent %r, recomputed %r"
                                % (want["agent"], agent_fmt))
            if want.get("energy") is not None and \
                    want["energy"] != _fmt(total_energy, 6):
                problems.append("expected total energy %r, recomputed %r"
                                % (want["energy"], _fmt(total_energy, 6)))
        if "dept_rows" in expected:
            for dept, want in expected["dept_rows"].items():
                bucket = by_dept.get(dept)
                if bucket is None:
                    problems.append("no department %r in page data" % dept)
                    continue
                row = "<td>%s</td><td>%d</td><td>%d</td><td>%s</td>" \
                      "<td>%s</td>" % (
                          html.escape(dept), bucket["spans"],
                          bucket["total_tokens"],
                          _fmt(bucket["wall_seconds"]),
                          _fmt(bucket["energy_wh"], 6))
                if row not in page:
                    problems.append("dept row %r not in page" % row)
                if want.get("spans") is not None and \
                        want["spans"] != bucket["spans"]:
                    problems.append("dept %r spans %r, recomputed %d"
                                    % (dept, want["spans"], bucket["spans"]))
                if want.get("tokens") is not None and \
                        want["tokens"] != bucket["total_tokens"]:
                    problems.append("dept %r tokens %r, recomputed %d"
                                    % (dept, want["tokens"],
                                       bucket["total_tokens"]))
                if want.get("wall") is not None and \
                        want["wall"] != _fmt(bucket["wall_seconds"]):
                    problems.append("dept %r wall %r, recomputed %r"
                                    % (dept, want["wall"],
                                       _fmt(bucket["wall_seconds"])))
                if want.get("energy") is not None and \
                        want["energy"] != _fmt(bucket["energy_wh"], 6):
                    problems.append("dept %r energy %r, recomputed %r"
                                    % (dept, want["energy"],
                                       _fmt(bucket["energy_wh"], 6)))
        if "meter_rows" in expected:
            for cust, want in expected["meter_rows"].items():
                meter = meters.get(cust)
                if meter is None:
                    problems.append("no meter for customer %r" % cust)
                    continue
                row = "<td>%s</td><td>%d</td><td>%d</td><td>%s</td>" \
                      "<td>%s</td><td>counters only, no payment " \
                      "attached</td>" % (
                          html.escape(cust), meter["spans"],
                          meter["total_tokens"],
                          _fmt(meter["wall_seconds"]),
                          _fmt(meter["energy_wh"], 6))
                if row not in page:
                    problems.append("meter row %r not in page" % row)
                if want.get("tokens") is not None and \
                        want["tokens"] != meter["total_tokens"]:
                    problems.append("meter %r tokens %r, recomputed %d"
                                    % (cust, want["tokens"],
                                       meter["total_tokens"]))
        if "contains" in expected:
            for fragment in expected["contains"]:
                if fragment not in page:
                    problems.append("page lacks %r" % fragment)
        if expected.get("no_money"):
            for word in MONEY_WORDS:
                if word in page.lower():
                    problems.append("money string %r in dashboard output"
                                    % word)
        if expected.get("no_external"):
            for fragment in ("http://", "https://", "<script"):
                if fragment in page.lower():
                    problems.append("external resource marker %r in page"
                                    % fragment)
    detail = "; ".join(problems) if problems else "ok"
    return (not problems, detail, record)


# -------------------------------------------------------------- dispatch

RUNNERS = {
    "spans": lambda project_path, case, **kw: run_spans_case(
        project_path, case),
    "ledger": lambda project_path, case, **kw: run_ledger_case(
        project_path, case),
    "power": lambda project_path, case, **kw: run_power_case(
        project_path, case),
    "grader": lambda project_path, case, **kw: run_grader_case(
        project_path, case),
    "alerter": lambda project_path, case, **kw: run_alerter_case(
        project_path, case),
    "dashboard": lambda project_path, case, **kw: run_dashboard_case(
        project_path, case),
}


def run_case(project_path, case, model=None,
             endpoint="http://127.0.0.1:11434"):
    """Run one case. Returns (passed, detail, record)."""
    check = case["expected"].get("check")
    runner = RUNNERS.get(check)
    if runner is None:
        return (False, "unknown check %r" % (check,), {})
    return runner(project_path, case, model=model, endpoint=endpoint)
