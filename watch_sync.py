"""Watch imports, Apple Health support, and demo sync.

Carolits deliberately supports several paths because no single smartwatch
ecosystem covers everyone:

* ``Fitbit``        — live cloud OAuth sync (see :mod:`fitbit`).
* ``Apple Health``  — import the export ZIP or ``export.xml``.
* ``CSV / JSON``    — a generic table for Garmin, Samsung, Withings, or any
                      exporter that can produce date + metrics columns.
* ``Demo watch``    — generated readings for exploring the app.
"""

from __future__ import annotations

import io
import json
import random
import re
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any
from xml.etree import ElementTree as ET

import pandas as pd

import db
from sync_types import SyncResult

ALIASES = {
    "day": "day",
    "date": "day",
    "datetime": "day",
    "timestamp": "day",
    "start": "day",
    "start_date": "day",
    "weight": "weight_kg",
    "weight_kg": "weight_kg",
    "body_mass": "weight_kg",
    "body_mass_kg": "weight_kg",
    "weight_lb": "weight_lb",
    "weight_lbs": "weight_lb",
    "sleep": "sleep_h",
    "sleep_h": "sleep_h",
    "sleep_hours": "sleep_h",
    "hours_slept": "sleep_h",
    "sleep_minutes": "sleep_minutes",
    "steps": "steps",
    "step_count": "steps",
    "workout_min": "workout_min",
    "workout_minutes": "workout_min",
    "active_minutes": "workout_min",
    "exercise_minutes": "workout_min",
    "resting_hr": "resting_hr",
    "resting_heart_rate": "resting_hr",
    "rhr": "resting_hr",
    "heart_rate": "resting_hr",
}

APPLE_SLEEP_TYPES = {
    "HKCategoryValueSleepAnalysisAsleep",
    "HKCategoryValueSleepAnalysisAsleepCore",
    "HKCategoryValueSleepAnalysisAsleepDeep",
    "HKCategoryValueSleepAnalysisAsleepREM",
    "HKCategoryValueSleepAnalysisAsleepUnspecified",
}


def _normalise(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(name).strip().lower()).strip("_")


def _as_float(value: Any) -> float | None:
    try:
        if value is None or value == "" or pd.isna(value):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _day(value: Any) -> str | None:
    try:
        stamp = pd.to_datetime(value, errors="coerce")
    except (TypeError, ValueError):
        return None
    if pd.isna(stamp):
        return None
    return stamp.date().isoformat()


def _clean_table(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.copy()
    frame.columns = [_normalise(column) for column in frame.columns]
    keep: dict[str, str] = {}
    for column in frame.columns:
        target = ALIASES.get(column)
        if target and target not in keep.values():
            keep[column] = target
    return frame[list(keep)].rename(columns=keep)


def import_table(
    frame: pd.DataFrame,
    *,
    provider: str = "File import",
    detail: str = "",
) -> SyncResult:
    """Import a dataframe with a date and any recognised metric columns."""
    result = SyncResult(provider=provider)
    if frame is None or frame.empty:
        result.error = "The file did not contain any rows."
        return result

    clean = _clean_table(frame)
    if "day" not in clean.columns:
        result.error = "No date column was found. Include a column named date or day."
        return result

    metric_columns = [column for column in clean.columns if column != "day"]
    if not metric_columns:
        result.error = (
            "No recognised metric columns were found. Use steps, sleep_h, "
            "resting_hr, workout_min, or weight_kg."
        )
        return result

    for _, row in clean.iterrows():
        day = _day(row.get("day"))
        if not day:
            continue
        values: dict[str, Any] = {}
        weight_kg = _as_float(row.get("weight_kg"))
        weight_lb = _as_float(row.get("weight_lb"))
        if weight_kg is None and weight_lb is not None:
            weight_kg = weight_lb / 2.2046226218
        if weight_kg is not None:
            values["weight_kg"] = round(weight_kg, 2)

        sleep_h = _as_float(row.get("sleep_h"))
        sleep_minutes = _as_float(row.get("sleep_minutes"))
        if sleep_h is None and sleep_minutes is not None:
            sleep_h = sleep_minutes / 60
        if sleep_h is not None:
            values["sleep_h"] = round(sleep_h, 2)

        steps = _as_float(row.get("steps"))
        if steps is not None:
            values["steps"] = int(steps)

        workout = _as_float(row.get("workout_min"))
        if workout is not None:
            values["workout_min"] = int(workout)

        resting = _as_float(row.get("resting_hr"))
        if resting is not None:
            values["resting_hr"] = int(resting)

        result.rows_seen += 1
        if values and db.upsert_watch_log(day, values):
            result.days_updated += 1

    if result.rows_seen == 0:
        result.error = "None of the rows had a valid date."
    elif result.days_updated == 0:
        result.warnings.append("All of those days already had manual readings.")
    return result.record(detail)


def import_csv(data: bytes, *, provider: str = "CSV import") -> SyncResult:
    last_error: Exception | None = None
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            frame = pd.read_csv(io.BytesIO(data), encoding=encoding)
            return import_table(frame, provider=provider)
        except (UnicodeDecodeError, pd.errors.ParserError) as exc:
            last_error = exc
    result = SyncResult(provider=provider)
    result.error = f"That CSV could not be read: {last_error}"
    return result


def import_json(data: bytes, *, provider: str = "JSON import") -> SyncResult:
    result = SyncResult(provider=provider)
    try:
        payload = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        result.error = f"That JSON could not be read: {exc}"
        return result

    if isinstance(payload, dict):
        lists = [value for value in payload.values() if isinstance(value, list)]
        payload = lists[0] if lists else [payload]
    try:
        frame = pd.DataFrame(payload)
    except (TypeError, ValueError) as exc:
        result.error = f"That JSON is not a table of readings: {exc}"
        return result
    return import_table(frame, provider=provider)


def import_file(data: bytes, filename: str) -> SyncResult:
    """Dispatch a user upload by extension, including Apple Health exports."""
    lower = filename.lower()
    if lower.endswith(".zip") or zipfile.is_zipfile(io.BytesIO(data)):
        return import_apple_health(data, filename)
    if lower.endswith(".xml"):
        return import_apple_health(data, filename)
    if lower.endswith(".json"):
        return import_json(data, provider="JSON import")
    if lower.endswith(".csv"):
        return import_csv(data, provider="CSV import")
    return import_csv(data, provider="Watch import")


# --------------------------------------------------------------------------- #
# Apple Health
# --------------------------------------------------------------------------- #
def _apple_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S %z", "%Y-%m-%d %H:%M:%S.%f %z"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def _apple_value(raw: str | None) -> float | None:
    try:
        return float(raw) if raw not in (None, "") else None
    except ValueError:
        return None


def _apple_xml_source(data: bytes) -> tuple[Any, Any]:
    """Return an XML stream and something that can be closed afterwards."""
    buffer = io.BytesIO(data)
    if zipfile.is_zipfile(buffer):
        buffer.seek(0)
        archive = zipfile.ZipFile(buffer)
        members = [
            name
            for name in archive.namelist()
            if name.lower().endswith("export.xml")
        ]
        if not members:
            archive.close()
            raise ValueError("That ZIP does not contain an Apple Health export.xml.")
        member = archive.open(members[0])
        return member, (member, archive, buffer)
    buffer.seek(0)
    return buffer, (buffer,)


def import_apple_health(data: bytes, filename: str = "export.zip") -> SyncResult:
    """Aggregate an Apple Health export into daily watch readings."""
    result = SyncResult(provider="Apple Health")
    metrics: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"steps": 0.0, "sleep_h": 0.0, "hr_sum": 0.0, "hr_count": 0}
    )

    try:
        source, resources = _apple_xml_source(data)
    except (ValueError, zipfile.BadZipFile) as exc:
        result.error = str(exc)
        return result

    try:
        context = ET.iterparse(source, events=("end",))
        for index, (_, element) in enumerate(context, start=1):
            if element.tag == "Record":
                record_type = element.get("type", "")
                start = _apple_dt(element.get("startDate"))
                end = _apple_dt(element.get("endDate"))
                value = _apple_value(element.get("value"))
                unit = (element.get("unit") or "").lower()

                if record_type == "HKQuantityTypeIdentifierBodyMass" and start and value:
                    if unit in ("lb", "lbs", "pound", "pounds"):
                        value = value * 0.45359237
                    day = start.date().isoformat()
                    previous = metrics[day].get("weight_seen")
                    if previous is None or start > previous:
                        metrics[day]["weight_kg"] = round(value, 2)
                        metrics[day]["weight_seen"] = start

                elif (
                    record_type == "HKQuantityTypeIdentifierStepCount"
                    and start
                    and value
                ):
                    metrics[start.date().isoformat()]["steps"] += value

                elif (
                    record_type == "HKQuantityTypeIdentifierRestingHeartRate"
                    and start
                    and value
                ):
                    day = start.date().isoformat()
                    metrics[day]["hr_sum"] += value
                    metrics[day]["hr_count"] += 1

                elif (
                    record_type == "HKCategoryTypeIdentifierSleepAnalysis"
                    and start
                    and end
                    and element.get("value") in APPLE_SLEEP_TYPES
                ):
                    hours = (end - start).total_seconds() / 3600
                    if 0 < hours < 24:
                        metrics[end.date().isoformat()]["sleep_h"] += hours

            elif element.tag == "Workout":
                start = _apple_dt(element.get("startDate"))
                end = _apple_dt(element.get("endDate"))
                if start and end:
                    minutes = (end - start).total_seconds() / 60
                    if minutes > 0:
                        metrics[start.date().isoformat()]["workout_min"] = (
                            metrics[start.date().isoformat()].get("workout_min", 0)
                            + minutes
                        )

            element.clear()
            if index % 5000 == 0:
                context.root.clear()
    except (ET.ParseError, OSError, ValueError) as exc:
        result.error = f"That Apple Health export could not be read: {exc}"
        return result
    finally:
        for resource in reversed(resources):
            try:
                resource.close()
            except Exception:  # noqa: BLE001 - best-effort cleanup
                pass

    if not metrics:
        result.error = "No Apple Health readings were found in that file."
        return result

    for day, values in sorted(metrics.items()):
        clean: dict[str, Any] = {}
        if values.get("steps"):
            clean["steps"] = int(round(values["steps"]))
        if values.get("sleep_h"):
            clean["sleep_h"] = round(values["sleep_h"], 2)
        if values.get("workout_min"):
            clean["workout_min"] = int(round(values["workout_min"]))
        if values.get("hr_count"):
            clean["resting_hr"] = int(round(values["hr_sum"] / values["hr_count"]))
        if values.get("weight_kg"):
            clean["weight_kg"] = values["weight_kg"]
        result.rows_seen += 1
        if clean and db.upsert_watch_log(day, clean):
            result.days_updated += 1

    if result.days_updated == 0:
        result.warnings.append("All of those days already had manual readings.")
    result.warnings.append(
        "Apple Health may include readings from more than one device, so totals "
        "can be higher than a single watch."
    )
    return result.record(f"Imported {filename}")


# --------------------------------------------------------------------------- #
# Demo and dispatch
# --------------------------------------------------------------------------- #
def sync_demo(days: int = 7, *, today: date | None = None) -> SyncResult:
    """Generate stable, plausible watch readings for the last few days."""
    result = SyncResult(provider="Demo watch")
    end = today or date.today()
    rng = random.Random(end.toordinal())
    weight = 74.0 + rng.uniform(-1.5, 1.5)

    for offset in range(max(1, min(days, 30))):
        day = end - timedelta(days=offset)
        weight -= rng.uniform(-0.05, 0.12)
        values = {
            "steps": rng.randint(4800, 12800),
            "sleep_h": round(rng.uniform(6.0, 8.6), 2),
            "resting_hr": rng.randint(56, 76),
            "workout_min": rng.choice([0, 0, 15, 25, 35, 45]),
            "weight_kg": round(weight, 1),
        }
        result.rows_seen += 1
        if db.upsert_watch_log(day.isoformat(), values):
            result.days_updated += 1

    db.save_device(
        "demo",
        {
            "display_name": "Demo watch",
            "status": "connected",
            "last_sync_at": db.now_iso(),
            "metadata": {"kind": "simulator"},
        },
    )
    return result.record("Simulated watch readings")


def sync_provider(provider: str, days: int = 7) -> SyncResult:
    """Sync one provider by its internal key."""
    if provider == "fitbit":
        import fitbit

        return fitbit.sync(days)
    if provider == "demo":
        return sync_demo(days)
    result = SyncResult(provider=provider)
    result.error = f"{provider} does not support automatic sync."
    return result
