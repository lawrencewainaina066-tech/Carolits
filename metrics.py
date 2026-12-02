"""Small, dependency-free calculations used by the Carolits dashboard."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Iterable, Sequence


def bmi(weight_kg: float | None, height_cm: float | None) -> float | None:
    """Body mass index, or ``None`` when weight or height is missing."""
    if not weight_kg or not height_cm or height_cm <= 0:
        return None
    height_m = height_cm / 100
    return weight_kg / (height_m * height_m)


def bmi_category(value: float | None) -> str:
    """World Health Organization adult BMI band."""
    if value is None:
        return "Not enough data"
    if value < 18.5:
        return "Underweight"
    if value < 25:
        return "Healthy range"
    if value < 30:
        return "Overweight"
    return "Obese"


def streak(days: Iterable[str], today: date | None = None) -> int:
    """Count consecutive logged days ending today.

    If today has not been logged yet the streak still counts from yesterday,
    so the badge does not drop to zero every morning.
    """
    logged = set(days)
    if not logged:
        return 0

    cursor = today or date.today()
    if cursor.isoformat() not in logged:
        cursor -= timedelta(days=1)

    count = 0
    while cursor.isoformat() in logged:
        count += 1
        cursor -= timedelta(days=1)
    return count


def average(values: Sequence[float | int | None]) -> float | None:
    """Mean of the non-empty values, or ``None`` when there are none."""
    clean = [float(value) for value in values if value is not None]
    return sum(clean) / len(clean) if clean else None
