"""Silent-failure alerter.

Threshold policy reused from autonomous #14, the agent retirement
pipeline: a score below a threshold for N consecutive runs fires,
a score at or above the threshold resets the streak, and a forbidden
step fires immediately. This module adapts that policy to alerting
instead of retirement, and adds an error-rate rule: when the share
of failed spans in a run window passes a threshold, an alert fires.

The silent failure this catches is a degraded model response that
still returns HTTP 200: the span looks fine at the transport layer
but carries an empty output. Such a span counts as failed when the
error rate is computed.

Alerts go to a local append-only JSONL log. Telegram delivery is not
wired in: the bridge exists, but sending alerts to Nitish's phone
from a demo build is out of scope, and the README says so.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone

DEFAULT_SCORE_THRESHOLD = 0.70
DEFAULT_CONSECUTIVE = 3
DEFAULT_ERROR_RATE_THRESHOLD = 0.25


@dataclass(frozen=True)
class AlertPolicy:
    """Alert when score < threshold for `consecutive` runs in a row.

    A score at or above the threshold resets the streak. A forbidden
    step alerts on the first occurrence. An error rate above
    `error_rate_threshold` in a run window alerts too.
    """

    score_threshold: float = DEFAULT_SCORE_THRESHOLD
    consecutive: int = DEFAULT_CONSECUTIVE
    error_rate_threshold: float = DEFAULT_ERROR_RATE_THRESHOLD

    def __post_init__(self):
        if not 0.0 < self.score_threshold <= 1.0:
            raise ValueError("score_threshold must be in (0, 1]")
        if self.consecutive < 1:
            raise ValueError("consecutive must be >= 1")
        if not 0.0 < self.error_rate_threshold <= 1.0:
            raise ValueError("error_rate_threshold must be in (0, 1]")

    def evaluate_scores(self, history: list[dict]) -> dict:
        """history: scored runs, oldest first, each with score,
        run_id and forbidden_steps. Returns alert decision."""
        streak = 0
        for run in history:
            if run.get("forbidden_steps"):
                return {
                    "alert": True,
                    "reason": (
                        f"forbidden step(s) {run['forbidden_steps']} "
                        f"in run {run['run_id']}"
                    ),
                    "streak": streak + 1,
                    "rule": "forbidden_step",
                }
            if run["score"] < self.score_threshold:
                streak += 1
            else:
                streak = 0
        if streak >= self.consecutive:
            return {
                "alert": True,
                "reason": (
                    f"score below {self.score_threshold} for {streak} "
                    f"consecutive runs"
                ),
                "streak": streak,
                "rule": "score_streak",
            }
        return {
            "alert": False,
            "reason": (
                f"streak {streak}/{self.consecutive} below "
                f"{self.score_threshold}"
            ),
            "streak": streak,
            "rule": "score_streak",
        }

    def evaluate_error_rate(self, spans: list, run_id: str) -> dict:
        """Error rate over a list of spans. A span counts as failed when
        its status is ERROR, or when it returned HTTP 200 with an empty
        output (the silent-failure shape)."""
        if not spans:
            return {
                "alert": False,
                "reason": "no spans in window",
                "error_rate": 0.0,
                "rule": "error_rate",
            }
        failed = sum(1 for s in spans if span_failed(s))
        rate = failed / len(spans)
        if rate > self.error_rate_threshold:
            return {
                "alert": True,
                "reason": (
                    f"error rate {rate:.2f} above threshold "
                    f"{self.error_rate_threshold} in run {run_id} "
                    f"({failed} of {len(spans)} spans failed)"
                ),
                "error_rate": round(rate, 4),
                "rule": "error_rate",
            }
        return {
            "alert": False,
            "reason": (
                f"error rate {rate:.2f} at or below threshold "
                f"{self.error_rate_threshold} in run {run_id}"
            ),
            "error_rate": round(rate, 4),
            "rule": "error_rate",
        }


def span_failed(span) -> bool:
    """True when a span failed, including the silent-failure shape."""
    if span.status_code == "STATUS_CODE_ERROR":
        return True
    http_status = span.attributes.get("http.status_code", None)
    output_chars = span.attributes.get("finops.output_chars", None)
    if http_status == 200 and output_chars == 0:
        return True
    return False


class AlertLog:
    """Append-only JSONL alert log, fsynced on every write."""

    def __init__(self, path: str):
        self.path = path
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self._seq = 0
        if os.path.exists(path):
            for entry in self.entries():
                self._seq = max(self._seq, entry["seq"])

    def fire(self, decision: dict, run_ids: list[str]) -> dict:
        self._seq += 1
        entry = {
            "seq": self._seq,
            "ts": datetime.now(timezone.utc).isoformat(),
            "alert": True,
            "rule": decision.get("rule", ""),
            "reason": decision.get("reason", ""),
            "run_ids": list(run_ids),
        }
        with open(self.path, "a") as f:
            f.write(json.dumps(entry, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())
        return entry

    def entries(self) -> list[dict]:
        if not os.path.exists(self.path):
            return []
        with open(self.path) as f:
            return [json.loads(line) for line in f if line.strip()]
