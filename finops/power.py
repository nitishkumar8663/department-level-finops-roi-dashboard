"""Power readings from nvidia-smi, and energy arithmetic.

Cost on this box is watts, memory footprint and wall time, not money.
This module reads whole-GPU power draw from nvidia-smi. That is a
whole-GPU number, not per-process power, so energy per department is
an attributed share of the sampled draw, and the README says so.

No nvidia-smi, no reading: read_power_watts returns None instead of
inventing a number.
"""
from __future__ import annotations

import subprocess


def read_power_watts() -> float | None:
    """Current GPU power draw in watts, or None when unreadable."""
    try:
        out = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=power.draw",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return None
    if out.returncode != 0:
        return None
    try:
        watts = float(out.stdout.strip().splitlines()[0].strip())
    except (IndexError, ValueError):
        return None
    if watts <= 0 or watts > 1000:
        return None
    return watts


def sample_power_watts(samples: int = 3) -> list[float]:
    """Take up to `samples` readings, skipping unreadable ones."""
    readings = []
    for _ in range(samples):
        watts = read_power_watts()
        if watts is not None:
            readings.append(watts)
    return readings


def average_watts(readings: list[float]) -> float | None:
    if not readings:
        return None
    return sum(readings) / len(readings)


def energy_wh(avg_watts: float, wall_seconds: float) -> float:
    """Energy in watt-hours: watts times hours."""
    if wall_seconds <= 0:
        return 0.0
    return avg_watts * wall_seconds / 3600.0
