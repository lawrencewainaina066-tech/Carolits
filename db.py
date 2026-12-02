"""SQLite persistence for Carolits.

The database lives next to this file (``carolits.db``) by default. Set the
``CAROLITS_DB`` environment variable to point somewhere else, which is handy
for tests and for keeping data outside the repository.
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

APP_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = APP_DIR / "carolits.db"

LOG_FIELDS = (
    "weight_kg",
    "calories",
    "water_l",
    "sleep_h",
    "steps",
    "workout_min",
    "resting_hr",
    "notes",
)

DEFAULT_PROFILE: dict[str, Any] = {
    "name": "",
    "sex": "Prefer not to say",
    "age": None,
    "height_cm": None,
    "goal_weight_kg": None,
    "goal_calories": 2200.0,
    "goal_water_l": 2.5,
    "goal_sleep_h": 8.0,
    "goal_steps": 8000,
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS logs (
    day          TEXT PRIMARY KEY,
    weight_kg    REAL,
    calories     REAL,
    water_l      REAL,
    sleep_h      REAL,
    steps        INTEGER,
    workout_min  INTEGER,
    resting_hr   INTEGER,
    notes        TEXT,
    updated_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS profile (
    id              INTEGER PRIMARY KEY CHECK (id = 1),
    name            TEXT,
    sex             TEXT,
    age             INTEGER,
    height_cm       REAL,
    goal_weight_kg  REAL,
    goal_calories   REAL,
    goal_water_l    REAL,
    goal_sleep_h    REAL,
    goal_steps      INTEGER
);
"""


def db_path() -> Path:
    """Return the configured database file path."""
    return Path(os.environ.get("CAROLITS_DB", DEFAULT_DB_PATH))


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Open a short-lived connection and commit on success."""
    conn = sqlite3.connect(db_path())
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    """Create tables and the default profile when they are missing."""
    with connect() as conn:
        conn.executescript(SCHEMA)
        row = conn.execute("SELECT id FROM profile WHERE id = 1").fetchone()
        if row is None:
            columns = ", ".join(DEFAULT_PROFILE)
            placeholders = ", ".join(f":{column}" for column in DEFAULT_PROFILE)
            conn.execute(
                f"INSERT INTO profile (id, {columns}) VALUES (1, {placeholders})",
                DEFAULT_PROFILE,
            )


def get_profile() -> dict[str, Any]:
    """Return the stored profile, falling back to defaults for empty fields."""
    init_db()
    with connect() as conn:
        row = conn.execute("SELECT * FROM profile WHERE id = 1").fetchone()

    profile = dict(DEFAULT_PROFILE)
    if row is not None:
        for key in DEFAULT_PROFILE:
            if row[key] is not None:
                profile[key] = row[key]
    return profile


def save_profile(values: dict[str, Any]) -> None:
    """Insert or update the single profile row."""
    init_db()
    payload = {key: values.get(key, DEFAULT_PROFILE[key]) for key in DEFAULT_PROFILE}
    columns = ", ".join(payload)
    placeholders = ", ".join(f":{column}" for column in payload)
    updates = ", ".join(f"{column} = excluded.{column}" for column in payload)

    with connect() as conn:
        conn.execute(
            f"""
            INSERT INTO profile (id, {columns})
            VALUES (1, {placeholders})
            ON CONFLICT(id) DO UPDATE SET {updates}
            """,
            payload,
        )


def _is_blank(value: Any) -> bool:
    return value is None or value == "" or value == 0 or value == 0.0


def upsert_log(day: str, values: dict[str, Any]) -> None:
    """Insert or update one day.

    A day with every field blank is removed, so clearing a form deletes the
    entry instead of storing an empty row.
    """
    init_db()
    payload: dict[str, Any] = {"day": day}
    payload.update({field: values.get(field) for field in LOG_FIELDS})

    if all(_is_blank(payload[field]) for field in LOG_FIELDS):
        delete_log(day)
        return

    assignments = ", ".join(f"{field} = excluded.{field}" for field in LOG_FIELDS)
    with connect() as conn:
        conn.execute(
            f"""
            INSERT INTO logs (day, {", ".join(LOG_FIELDS)})
            VALUES (:day, {", ".join(":" + field for field in LOG_FIELDS)})
            ON CONFLICT(day) DO UPDATE SET
                {assignments},
                updated_at = datetime('now')
            """,
            payload,
        )


def get_log(day: str) -> dict[str, Any] | None:
    """Return one day's log, or ``None`` when it does not exist."""
    init_db()
    with connect() as conn:
        row = conn.execute("SELECT * FROM logs WHERE day = ?", (day,)).fetchone()
    return dict(row) if row is not None else None


def list_logs(limit: int | None = None) -> list[dict[str, Any]]:
    """Return logs newest first."""
    init_db()
    query = "SELECT * FROM logs ORDER BY day DESC"
    params: tuple[Any, ...] = ()
    if limit is not None:
        query += " LIMIT ?"
        params = (limit,)

    with connect() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(row) for row in rows]


def delete_log(day: str) -> None:
    """Delete one day's log if present."""
    init_db()
    with connect() as conn:
        conn.execute("DELETE FROM logs WHERE day = ?", (day,))
