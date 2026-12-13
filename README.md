# Department-Level FinOps and ROI Dashboard

Telemetry,
ROI and customer health. A telemetry pipeline attributing token
spend, watts and wall time per customer team, to prove product value
with measurements instead of claims.

## What this is

A Python library (`finops`, stdlib only) plus a demo that records a
real agent run and builds a static HTML dashboard from the recorded
spans. The run triages 3 fixed support tickets with a local model,
and every number on the dashboard comes from that run, the ledger,
or the timed manual baseline. Nothing is asserted.

## The cost rule

Cost on this box is watts, memory footprint and wall time, NOT money.
There is no per-token charge on this box, so there is no bill to
attribute. Tokens are counted from the model server response, watts
come from nvidia-smi, wall time comes from the span timestamps.
Billing meters are counters per customer only, with no payment
attached, and no live charge ever runs. Any money string in a ledger
entry, meter or dashboard output is a test failure.

## What is new versus what is reused

Reused, not rebuilt:

- **Trajectory grading, from agentic P10** (`agentic-projects/project-10-trajectory-eval-ci-gate/`):
  the golden DAG, the step-level scorer and the gate semantics. This
  project only adapts it: it builds a 9-step golden DAG for the
  triage task (lookup, draft and send per ticket) and converts spans
  into a P10 trajectory (`finops/grader.py`). There is no local
  fallback scorer; if P10 is not on the box, grading raises instead
  of passing silently.
- **Threshold policy, from autonomous #14** (`autonomous-projects/project-14-agent-retirement-pipeline/`):
  retire when the score drops below a threshold for N consecutive
  runs, with a forbidden step firing immediately. Adapted here from
  retirement to alerting, plus an error-rate rule
  (`finops/alerter.py`).
- **Ledger pattern, from autonomous #1** (`autonomous-projects/project-01-a2a-commerce-gateway/`):
  append-only JSONL, fsynced on every write, sequence numbers from
  1, state rebuilt by replaying the file. The escrow ledger moved
  money states; this ledger moves usage counters only
  (`finops/ledger.py`).
- **Power readings, from nvidia-smi**, and the live dispatcher
  (:18791) as the box baseline. The demo model call goes through
  Ollama directly, so token counts come from the model server
  response.

New in this project:

- **Span exporter** (`finops/spans.py`): a minimal OTel-compatible
  JSON span exporter in stdlib. The opentelemetry package is not
  installed on this box, and the stdlib exporter is the lower-risk
  path; the spans are the artifact, not the SDK. Spans carry trace
  and span ids, unix-nano timestamps, status, and attributes for
  department, customer, task, tokens, HTTP status and output size.
- **Cost-attribution ledger** (`finops/ledger.py`): one entry per
  finished span with tokens, wall time, sampled watts and derived
  energy, aggregated per department and per customer.
- **Time-saved dashboard** (`finops/dashboard.py`): a static HTML
  page built from recorded spans, in the same code-built style as
  the report cards. No Grafana and no OTel collector exist on this
  box, so the static page is the dashboard.
- **Silent-failure alerter** (`finops/alerter.py`): the adapted
  threshold policy plus the error-rate rule. The failure it catches
  is a degraded model response that still returns HTTP 200 with an
  empty output; such a span counts as failed.
- **Billing meters** (`finops/ledger.py`): counters per customer
  derived from the ledger. Reading a meter never increments it.
- **Manual baseline** (`demo/manual_baseline.json`): the same 3
  tickets done by hand once, timed. See the limits below.

## The pipeline

1. `demo/record_run.py` runs the agent: per ticket, a lookup span
   (fixture read), a draft span (local model call through Ollama,
   gemma3:4b-it-q8_0), and a send span (reply recorded as sent),
   under one parent span. Tokens come from the Ollama response,
   watts are sampled from nvidia-smi around each model call.
2. Each finished ticket span is recorded in `demo/ledger.jsonl`.
3. The run is graded with the reused P10 grader, and the alerter
   checks the score and the error rate.
4. `demo/dashboard.html` is built from the ledger and the manual
   baseline: cost by department, billing meters by customer, time
   saved, and alerts.
5. `demo/force_silent_failure.py` injects the failure: three
   consecutive degraded runs (every draft returns HTTP 200 with an
   empty output, no send step), graded and run through the threshold
   policy until the alert fires.

## Run the demo and tests

```bash
python3 -m unittest discover -s tests -v
python3 demo/record_run.py
python3 demo/force_silent_failure.py
```

The recorded run needs Ollama on 127.0.0.1:11434 with
gemma3:4b-it-q8_0, and nvidia-smi for watts. If either is missing,
`record_run.py` fails loudly instead of writing fake spans. The
forced silent failure needs no model and runs anywhere.

## Measured results (recorded run, 24 Nov 2026)

Run `run-2026-11-24-001`, model gemma3:4b-it-q8_0 through Ollama.
10 spans (1 parent, 9 ticket steps), P10 grade 1.0, no forbidden steps, no alerts
fired. Full numbers in `demo/evidence.txt`; the dashboard shows the
same numbers.

- Cost by department: support 179 tokens, 1.57 s wall, 0.007612 Wh;
  billing 211 tokens, 1.76 s wall, 0.012663 Wh; operations 191 tokens,
  1.55 s wall, 0.011146 Wh. Total 581 tokens, 4.88 s wall, 0.031421 Wh.
- Billing meters: acme 390 tokens, 3.33 s wall, 0.020275 Wh across 6
  spans; globex 191 tokens, 1.55 s wall, 0.011146 Wh across 3 spans.
  Counters only, no payment attached. Reading a meter never
  increments it.
- Time saved: manual baseline 17.75 s against agent 4.88 s, so
  12.87 s saved, ratio 3.64. Wall time varies with model load state:
  an earlier run of the same demo, with the model cold, took 13.31 s
  wall for 578 tokens (first draft 10.03 s including load), ratio
  1.33. The saved figure is for the recorded run, not a guarantee.
- Silent failure: three consecutive degraded runs (every draft
  returning HTTP 200 with an empty output, no send step) each graded
  0.3333 by P10. No alert after run 1 or 2; the alert fired on run
  3, and the error-rate rule also fired at 0.50 against a 0.25
  threshold. Evidence in `demo/silent_failure_evidence.txt` and
  `demo/alerts.jsonl`.

Re-running either demo clears its previous outputs first, so totals
never double-count a past run.

## Honest limits

- **Cost is watts and wall time, not money.** There is no bill, so
  no money claim is made anywhere.
- **Watts are whole-GPU power draw**, not metered per-process
  power. Energy per department is an attributed share of the sampled
  draw, not a per-process measurement.
- **The manual baseline is one run by one builder, and the builder
  is an AI session**, so it is faster than a typical human operator.
  The reported time saved is a lower bound, not a typical-human
  figure. The baseline file records its method and this limit.
- **The dashboard is static HTML, not Grafana.** There is no OTel
  collector on the box.
- **Token counts come from the model server response**, not from an
  independent tokenizer.
- **Alerts go to a local log only.** Telegram delivery is not wired
  in; sending alerts to a phone from a demo build is out of scope.
- **No real customers, no real departments.** acme and globex are
  synthetic fixture customers, and support, billing and operations
  are fixture departments.

## Layout

```text
finops/           library: spans.py (OTel JSON exporter), power.py
                  (nvidia-smi), ledger.py (cost ledger and billing
                  meters), grader.py (P10 adapter), alerter.py
                  (threshold policy and alert log), baseline.py
                  (manual baseline), dashboard.py (static HTML)
demo/             record_run.py, force_silent_failure.py,
                  manual_baseline.json, orders_fixture.json,
                  recorded_spans.jsonl, ledger.jsonl, dashboard.html,
                  sent_replies.jsonl, alerts.jsonl, evidence.txt,
                  silent_failure_evidence.txt
tests/            test_spans.py, test_ledger.py, test_power.py,
                  test_grader.py, test_alerter.py, test_dashboard.py
EVAL.md           frozen eval v1, adopted 13 Dec 2026 (100 cases, 100/100)
pyproject.toml    setuptools, stdlib only
```

## Version

0.1.0, stdlib only, Python 3.11 or newer, tested on the Spark
(Python 3.12.3).
