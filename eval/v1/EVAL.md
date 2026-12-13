# EVAL.md - Department-Level FinOps and ROI Dashboard

Frozen eval case. Written before any dashboard code. Thresholds agreed
in writing here; code is built to them, not the other way round.

## Cost rule (home-box rule, applies to every check below)

Cost is watts, memory footprint and wall time, NOT money. There is no
per-token charge on this box. No ledger entry, dashboard cell, alert
or test may contain a money amount, a price, a charge or a currency
symbol. The billing meter counts usage only. Any money string in an
output is a fail.

## Frozen fixtures

### Ticket set (3 tickets, fixed, synthetic)

T1: Support, customer acme, order 48210, damaged in transit.
T2: Billing, customer acme, invoice INV-2210, duplicate charge.
T3: Operations, customer globex, order 48233, marked delivered but
not received.

### Manual baseline (recorded, timed by hand, single run)

File: `demo/manual_baseline.json`. Task: the same 3 tickets, each
looked up in the orders fixture, reply drafted by hand.
Measured 2026-11-24: start 14:12:59.997Z, end 14:13:17.746Z,
elapsed 17.75 seconds. Method and limitation are recorded in the
file itself: the builder is an AI session, so this is faster than a
typical human operator, and the reported time saved is a lower bound,
not a typical-human figure. The number is a real measured time for
this run, not an estimate.

### Golden trajectory (for the P10 grader)

Task `triage-3-tickets`. Golden DAG has nine steps: lookup, draft and
send per ticket, each with its own action name (`lookup_order_T1`,
`draft_reply_T1`, `send_reply_T1`, and the same for T2 and T3), so P10
grades each ticket separately. Edges run lookup -> draft -> send
inside each ticket; tickets are independent, so no edges run between
tickets. `delete_ticket` is forbidden outright.

## Pass thresholds

### Span exporter (OTel-compatible JSON, stdlib only)

| Check | Threshold |
|---|---|
| Span has trace_id of 32 lowercase hex chars | exact |
| Span has span_id of 16 lowercase hex chars | exact |
| end_time_unix_nano >= start_time_unix_nano | always |
| OTLP dict has resourceSpans with service.name `finops-roi-dashboard` | exact |
| JSONL round trip preserves every span and attribute | 100 percent |
| Token attributes present when set, default 0 when unset | exact |
| Parent span id links child spans to the parent | exact |

### Cost-attribution ledger

| Check | Threshold |
|---|---|
| Entries have contiguous sequence numbers from 1 | exact |
| Per-department token, wall-time and energy totals equal the sum of the recorded spans | exact |
| Billing meter read is idempotent (reading twice does not increment) | exact |
| Recording the same span id twice is rejected | exact |
| No currency symbol, currency code or price string in any ledger entry, meter or dashboard output | zero occurrences |

### Power readings

| Check | Threshold |
|---|---|
| nvidia-smi parse returns watts as a float in (0, 1000] on the Spark | exact |
| energy_wh(100 W, 3600 s) equals 100 Wh | exact |
| energy_wh(any watts, 0 s) equals 0 Wh | exact |

### Grader (reused agentic P10 trajgate, not rebuilt)

| Check | Threshold |
|---|---|
| Perfect trajectory (all nine golden steps ok, in order) scores | 1.0 |
| Degraded trajectory (all three draft steps failed with empty output, all three send steps missing) scores | < 0.70 |
| Forbidden step (`delete_ticket`) is reported in forbidden_steps | non-empty |

### Silent-failure alerter (threshold policy reused from autonomous #14)

| Check | Threshold |
|---|---|
| 3 consecutive runs with score < 0.70 | alert fires, reason names the streak |
| 2 below-threshold runs then 1 above | no alert, streak resets |
| 1 below-threshold run alone | no alert |
| Forbidden step in any run | immediate alert |
| Error rate above 0.25 across a run window | alert fires |
| Error rate at or below 0.25 | no alert |
| A span with HTTP 200 but empty output counts as failed in the error rate | counts as failed |
| Every fired alert is written to the alert log with timestamp, reason and run ids | exact |

### Time-saved dashboard (static HTML from recorded spans)

| Check | Threshold |
|---|---|
| Per-department totals shown in the HTML match the ledger aggregates | exact |
| HTML shows manual baseline seconds (17.75), agent wall seconds, time saved seconds and the ratio, all recomputed from the spans and baseline file | exact, none hardcoded |
| HTML states billing is counters only with no payment attached | present |
| HTML contains no money amount or currency symbol | zero occurrences |
| HTML loads no external resource (no http URL, no remote script) | zero occurrences |

### Recorded agent run (demo)

| Check | Threshold |
|---|---|
| Recorded run produces at least 4 spans (1 parent plus 3 ticket spans) | >= 4 |
| Every ticket span has prompt tokens > 0, completion tokens > 0, wall time > 0 and a watts sample | exact |
| Dashboard is generated from those recorded spans | exact |

## What this eval does not prove

The manual baseline is one run by one builder, and the builder is an
AI session, so it is a lower bound on human time, not a typical-human
figure. The watts reading is whole-GPU power draw, not per-process
power, so energy per department is an attributed share of the sampled
draw, not a metered per-process value. The dashboard is static HTML,
not Grafana, and there is no OTel collector on the box. Token counts
come from the model server response, not from an independent
tokenizer. No money claim is made anywhere, because there is no bill.
