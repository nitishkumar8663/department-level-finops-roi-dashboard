"""Static HTML dashboard, built from recorded spans only.

Same code-built style as the Spark report cards: plain HTML tables,
no external assets, no remote scripts, no framework. Every number on
the page is recomputed from the ledger and the baseline file at build
time; nothing is hardcoded.

Cost is watts, memory footprint and wall time, not money. Billing is
counters only, with no payment attached.
"""
from __future__ import annotations

import html

from .baseline import ManualBaseline, time_saved_seconds
from .ledger import MONEY_WORDS, CostLedger


def _row(cells: list[str]) -> str:
    return "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"


def _fmt(value, places: int = 2) -> str:
    if isinstance(value, float):
        return f"{value:.{places}f}"
    return str(value)


def build_dashboard(
    ledger_path: str,
    baseline: ManualBaseline,
    alerts: list[dict],
    out_path: str,
    run_id: str = "",
) -> str:
    ledger = CostLedger(ledger_path)
    by_dept = ledger.aggregate_by_department()
    meters = ledger.billing_meters()
    entries = ledger.entries()
    agent_wall = sum(e["wall_seconds"] for e in entries)
    saved = time_saved_seconds(baseline, agent_wall)
    # One rounded value for both rows: the total row and the
    # time-saved row must show the same agent wall time, not two
    # roundings of the same sum that differ in the last digit.
    agent_wall = saved["agent_seconds"]
    total_tokens = sum(e["total_tokens"] for e in entries)
    total_energy = sum(e["energy_wh"] or 0.0 for e in entries)

    dept_rows = ""
    for dept in sorted(by_dept):
        b = by_dept[dept]
        dept_rows += _row(
            [
                html.escape(dept),
                str(b["spans"]),
                str(b["total_tokens"]),
                _fmt(b["wall_seconds"]),
                _fmt(b["energy_wh"], 6),
            ]
        )

    meter_rows = ""
    for customer in sorted(meters):
        m = meters[customer]
        meter_rows += _row(
            [
                html.escape(customer),
                str(m["spans"]),
                str(m["total_tokens"]),
                _fmt(m["wall_seconds"]),
                _fmt(m["energy_wh"], 6),
                "counters only, no payment attached",
            ]
        )

    alert_rows = ""
    if alerts:
        for a in alerts:
            alert_rows += _row(
                [
                    html.escape(a.get("ts", "")),
                    html.escape(a.get("rule", "")),
                    html.escape(a.get("reason", "")),
                ]
            )
    else:
        alert_rows = _row(["-", "-", "No alerts fired for this run."])

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>FinOps and ROI dashboard, run {html.escape(run_id)}</title>
<style>
body {{ font-family: sans-serif; margin: 2em; color: #111; }}
table {{ border-collapse: collapse; margin: 1em 0; }}
th, td {{ border: 1px solid #999; padding: 0.4em 0.8em; text-align: left; }}
th {{ background: #eee; }}
.note {{ color: #444; }}
</style>
</head>
<body>
<h1>Department-level FinOps and ROI dashboard</h1>
<p class="note">Run {html.escape(run_id)}. Static page built from recorded spans.
Cost is watts and wall time, not money. Billing meters are counters
only, with no payment attached.</p>

<h2>Cost by department</h2>
<table>
<tr><th>Department</th><th>Spans</th><th>Total tokens</th><th>Wall time (s)</th><th>Energy (Wh)</th></tr>
{dept_rows}
<tr><td><b>Total</b></td><td><b>{len(entries)}</b></td><td><b>{total_tokens}</b></td><td><b>{_fmt(agent_wall)}</b></td><td><b>{_fmt(total_energy, 6)}</b></td></tr>
</table>

<h2>Billing meters by customer</h2>
<table>
<tr><th>Customer</th><th>Spans</th><th>Total tokens</th><th>Wall time (s)</th><th>Energy (Wh)</th><th>Billing</th></tr>
{meter_rows}
</table>

<h2>Time saved against the manual baseline</h2>
<p>Manual baseline: {baseline.tickets} tickets done by hand once, timed:
{_fmt(baseline.elapsed_seconds)} seconds, measured {html.escape(baseline.measured_at)}.</p>
<table>
<tr><th>Manual (s)</th><th>Agent (s)</th><th>Saved (s)</th><th>Ratio (manual / agent)</th></tr>
{_row([_fmt(saved["manual_seconds"]), _fmt(saved["agent_seconds"]), _fmt(saved["saved_seconds"]), _fmt(saved["ratio"])])}
</table>
<p class="note">{html.escape(baseline.limitation)}</p>

<h2>Silent-failure alerts</h2>
<table>
<tr><th>Time</th><th>Rule</th><th>Reason</th></tr>
{alert_rows}
</table>

<p class="note">Limits: watts are whole-GPU power draw from nvidia-smi, not
metered per-process power, so energy per department is an attributed
share of the sampled draw. Token counts come from the model server
response. There is no OTel collector and no Grafana on this box; this
static page is the dashboard.</p>
</body>
</html>
"""
    for word in MONEY_WORDS:
        if word in page.lower():
            raise ValueError(f"money string {word!r} in dashboard output")
    with open(out_path, "w") as f:
        f.write(page)
    return out_path
