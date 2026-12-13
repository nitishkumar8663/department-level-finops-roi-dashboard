"""Minimal OTel-compatible span exporter, stdlib only.

The opentelemetry Python package is not installed on this box, so this
module writes spans in the OTLP JSON shape directly. The spans are the
artifact, not the SDK. Each span carries the fields an OTel collector
would expect: trace id, span id, parent span id, name, kind, start and
end times in unix nanoseconds, status, attributes and events.

There is no OTel collector on the box. Spans are written to JSONL, one
OTLP-shaped span per line, and the dashboard and ledger read that file.
"""
from __future__ import annotations

import json
import os
import secrets
import time
from dataclasses import dataclass, field

SERVICE_NAME = "finops-roi-dashboard"

STATUS_UNSET = "STATUS_CODE_UNSET"
STATUS_OK = "STATUS_CODE_OK"
STATUS_ERROR = "STATUS_CODE_ERROR"


def _trace_id() -> str:
    return secrets.token_hex(16)


def _span_id() -> str:
    return secrets.token_hex(8)


def _now_ns() -> int:
    return time.time_ns()


@dataclass
class Span:
    """One recorded unit of agent work."""

    name: str
    trace_id: str = field(default_factory=_trace_id)
    span_id: str = field(default_factory=_span_id)
    parent_span_id: str = ""
    kind: str = "SPAN_KIND_INTERNAL"
    start_time_unix_nano: int = field(default_factory=_now_ns)
    end_time_unix_nano: int = 0
    status_code: str = STATUS_UNSET
    status_message: str = ""
    attributes: dict = field(default_factory=dict)
    events: list = field(default_factory=list)

    def finish(self, status_code: str = STATUS_OK, message: str = "") -> "Span":
        self.end_time_unix_nano = _now_ns()
        self.status_code = status_code
        self.status_message = message
        return self

    @property
    def wall_ms(self) -> int:
        end = self.end_time_unix_nano or _now_ns()
        return max(0, (end - self.start_time_unix_nano) // 1_000_000)

    @property
    def wall_seconds(self) -> float:
        return self.wall_ms / 1000.0

    def set_attr(self, key: str, value) -> "Span":
        self.attributes[key] = value
        return self

    def add_event(self, name: str, attributes: dict | None = None) -> "Span":
        self.events.append(
            {
                "name": name,
                "time_unix_nano": _now_ns(),
                "attributes": dict(attributes or {}),
            }
        )
        return self

    def to_otlp_dict(self) -> dict:
        """One span in OTLP JSON shape."""
        return {
            "traceId": self.trace_id,
            "spanId": self.span_id,
            "parentSpanId": self.parent_span_id,
            "name": self.name,
            "kind": self.kind,
            "startTimeUnixNano": str(self.start_time_unix_nano),
            "endTimeUnixNano": str(self.end_time_unix_nano),
            "status": {"code": self.status_code, "message": self.status_message},
            "attributes": [
                {"key": k, "value": _otlp_value(v)}
                for k, v in self.attributes.items()
            ],
            "events": [
                {
                    "name": e["name"],
                    "timeUnixNano": str(e["time_unix_nano"]),
                    "attributes": [
                        {"key": k, "value": _otlp_value(v)}
                        for k, v in e["attributes"].items()
                    ],
                }
                for e in self.events
            ],
        }

    def to_resource_dict(self) -> dict:
        """One span wrapped as a resourceSpans entry."""
        return {
            "resource": {
                "attributes": [
                    {"key": "service.name", "value": {"stringValue": SERVICE_NAME}}
                ]
            },
            "scopeSpans": [
                {"scope": {"name": "finops"}, "spans": [self.to_otlp_dict()]}
            ],
        }

    @classmethod
    def from_otlp_dict(cls, data: dict) -> "Span":
        attrs = {}
        for item in data.get("attributes", []):
            attrs[item["key"]] = _from_otlp_value(item["value"])
        span = cls(
            name=data["name"],
            trace_id=data["traceId"],
            span_id=data["spanId"],
            parent_span_id=data.get("parentSpanId", ""),
            kind=data.get("kind", "SPAN_KIND_INTERNAL"),
            start_time_unix_nano=int(data["startTimeUnixNano"]),
            end_time_unix_nano=int(data.get("endTimeUnixNano", "0")),
            status_code=data.get("status", {}).get("code", STATUS_UNSET),
            status_message=data.get("status", {}).get("message", ""),
            attributes=attrs,
        )
        return span


def _otlp_value(value) -> dict:
    if isinstance(value, bool):
        return {"boolValue": value}
    if isinstance(value, int):
        return {"intValue": str(value)}
    if isinstance(value, float):
        return {"doubleValue": value}
    return {"stringValue": str(value)}


def _from_otlp_value(value: dict):
    if "intValue" in value:
        return int(value["intValue"])
    if "doubleValue" in value:
        return float(value["doubleValue"])
    if "boolValue" in value:
        return bool(value["boolValue"])
    return value.get("stringValue", "")


class SpanExporter:
    """Collects spans in memory and writes them as JSONL."""

    def __init__(self, path: str):
        self.path = path
        self.spans: list[Span] = []

    def start_span(
        self,
        name: str,
        parent: Span | None = None,
        trace_id: str | None = None,
        **attrs,
    ) -> Span:
        span = Span(
            name=name,
            trace_id=trace_id or (parent.trace_id if parent else _trace_id()),
            parent_span_id=parent.span_id if parent else "",
        )
        for key, value in attrs.items():
            span.set_attr(key, value)
        self.spans.append(span)
        return span

    def export_jsonl(self) -> str:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "w") as f:
            for span in self.spans:
                f.write(json.dumps(span.to_resource_dict(), sort_keys=True) + "\n")
        return self.path


def load_spans_jsonl(path: str) -> list[Span]:
    spans = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            entry = json.loads(line)
            for scope in entry.get("scopeSpans", []):
                for raw in scope.get("spans", []):
                    spans.append(Span.from_otlp_dict(raw))
    return spans


def span_tokens(span: Span) -> tuple[int, int]:
    """Return (prompt_tokens, completion_tokens), defaulting to 0."""
    prompt = span.attributes.get("llm.prompt_tokens", 0)
    completion = span.attributes.get("llm.completion_tokens", 0)
    return int(prompt), int(completion)
