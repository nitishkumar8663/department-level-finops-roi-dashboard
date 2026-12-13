"""Manual baseline record: one timed run of the fixed task, by hand."""
from __future__ import annotations

import json
from dataclasses import dataclass


@dataclass
class ManualBaseline:
    task: str
    tickets: int
    elapsed_seconds: float
    measured_at: str
    method: str
    limitation: str

    def to_dict(self) -> dict:
        return {
            "task": self.task,
            "tickets": self.tickets,
            "elapsed_seconds": self.elapsed_seconds,
            "measured_at": self.measured_at,
            "method": self.method,
            "limitation": self.limitation,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ManualBaseline":
        return cls(
            task=data["task"],
            tickets=int(data["tickets"]),
            elapsed_seconds=float(data["elapsed_seconds"]),
            measured_at=data["measured_at"],
            method=data["method"],
            limitation=data["limitation"],
        )

    @classmethod
    def load(cls, path: str) -> "ManualBaseline":
        with open(path) as f:
            return cls.from_dict(json.load(f))

    def save(self, path: str) -> None:
        with open(path, "w") as f:
            json.dump(self.to_dict(), f, indent=2, sort_keys=True)


def time_saved_seconds(baseline: ManualBaseline, agent_wall_seconds: float) -> dict:
    """Time saved, computed from measurements, never asserted.

    Returns saved seconds (negative when the agent was slower) and
    the ratio of manual time to agent time.
    """
    saved = baseline.elapsed_seconds - agent_wall_seconds
    ratio = (
        baseline.elapsed_seconds / agent_wall_seconds
        if agent_wall_seconds > 0
        else 0.0
    )
    return {
        "manual_seconds": baseline.elapsed_seconds,
        "agent_seconds": round(agent_wall_seconds, 3),
        "saved_seconds": round(saved, 3),
        "ratio": round(ratio, 2),
    }
