"""SQLite persistence for Carolits.

The database lives next to this file (``carolits.db``) by default. Set the
``CAROLITS_DB`` environment variable to point somewhere else, which is handy
for tests and for keeping data outside the repository.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

APP_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = APP_DIR / "carolits.db"

# Schema setup is idempotent but not free. Every query helper calls init_db(),
# so remember which database files are ready and only migrate them once per
# process (or again if the file is replaced or deleted).
_INIT_LOCK = threading.Lock()
_INITIALIZED: set[Path] = set()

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

WATCH_FIELDS = ("weight_kg", "sleep_h", "steps", "workout_min", "resting_hr")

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
    "checkin_enabled": 0,
    "checkin_deadline": "21:00",
    "alert_cooldown_hours": 12,
    "hr_min": 45,
    "hr_max": 110,
    "sleep_min_h": 5.0,
    "notify_vitals": 1,
    "monitor_enabled": 0,
    "emergency_note": "",
    "distress_phrase": "",
    "duress_code": "",
    "emergency_number": "112",
    "share_location": 1,
    "last_lat": None,
    "last_lon": None,
    "last_location_accuracy": None,
    "last_location_at": None,
}

PROFILE_COLUMNS = {
    "checkin_enabled": "INTEGER NOT NULL DEFAULT 0",
    "checkin_deadline": "TEXT NOT NULL DEFAULT '21:00'",
    "alert_cooldown_hours": "INTEGER NOT NULL DEFAULT 12",
    "hr_min": "INTEGER NOT NULL DEFAULT 45",
    "hr_max": "INTEGER NOT NULL DEFAULT 110",
    "sleep_min_h": "REAL NOT NULL DEFAULT 5.0",
    "notify_vitals": "INTEGER NOT NULL DEFAULT 1",
    "monitor_enabled": "INTEGER NOT NULL DEFAULT 0",
    "emergency_note": "TEXT NOT NULL DEFAULT ''",
    "distress_phrase": "TEXT NOT NULL DEFAULT ''",
    "duress_code": "TEXT NOT NULL DEFAULT ''",
    "emergency_number": "TEXT NOT NULL DEFAULT '112'",
    "share_location": "INTEGER NOT NULL DEFAULT 1",
    "last_lat": "REAL",
    "last_lon": "REAL",
    "last_location_accuracy": "REAL",
    "last_location_at": "TEXT",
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

CREATE TABLE IF NOT EXISTS contacts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    relationship    TEXT,
    phone           TEXT,
    email           TEXT,
    priority        INTEGER NOT NULL DEFAULT 1,
    notify_sms      INTEGER NOT NULL DEFAULT 1,
    notify_email    INTEGER NOT NULL DEFAULT 1,
    active          INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS checkins (
    day             TEXT PRIMARY KEY,
    checked_in_at   TEXT NOT NULL,
    note            TEXT
);

CREATE TABLE IF NOT EXISTS devices (
    provider          TEXT PRIMARY KEY,
    display_name      TEXT,
    status            TEXT NOT NULL DEFAULT 'disconnected',
    external_user_id  TEXT,
    access_token      TEXT,
    refresh_token     TEXT,
    token_expires_at  TEXT,
    last_sync_at      TEXT,
    last_error        TEXT,
    metadata          TEXT
);

CREATE TABLE IF NOT EXISTS alert_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT NOT NULL,
    kind        TEXT NOT NULL,
    severity    TEXT NOT NULL DEFAULT 'warning',
    message     TEXT NOT NULL,
    dedup_key   TEXT UNIQUE,
    channels    TEXT,
    recipients  TEXT,
    status      TEXT NOT NULL DEFAULT 'simulated',
    error       TEXT,
    sent_at     TEXT
);

CREATE TABLE IF NOT EXISTS device_syncs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    provider      TEXT NOT NULL,
    synced_at     TEXT NOT NULL,
    days_updated  INTEGER NOT NULL DEFAULT 0,
    detail        TEXT
);
"""


def db_path() -> Path:
    """Return the configured database file path."""
    return Path(os.environ.get("CAROLITS_DB", DEFAULT_DB_PATH))


def now_iso() -> str:
    """Return the current local time as an ISO string with seconds."""
    return datetime.now().isoformat(timespec="seconds")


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


def _ensure_profile_columns(conn: sqlite3.Connection) -> None:
    """Add profile columns introduced after the first release."""
    existing = {row["name"] for row in conn.execute("PRAGMA table_info(profile)")}
    for column, definition in PROFILE_COLUMNS.items():
        if column not in existing:
            conn.execute(f"ALTER TABLE profile ADD COLUMN {column} {definition}")


def init_db() -> None:
    """Create tables, migrate the profile, and seed defaults when missing."""
    path = db_path().expanduser().resolve()
    with _INIT_LOCK:
        if path in _INITIALIZED and path.exists():
            return
        with connect() as conn:
            conn.executescript(SCHEMA)
            _ensure_profile_columns(conn)
            row = conn.execute("SELECT id FROM profile WHERE id = 1").fetchone()
            if row is None:
                columns = ", ".join(DEFAULT_PROFILE)
                placeholders = ", ".join(f":{column}" for column in DEFAULT_PROFILE)
                conn.execute(
                    f"INSERT INTO profile (id, {columns}) VALUES (1, {placeholders})",
                    DEFAULT_PROFILE,
                )
        _INITIALIZED.add(path)


# --------------------------------------------------------------------------- #
# Profile
# --------------------------------------------------------------------------- #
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


def save_location(lat: float, lon: float, accuracy: float | None = None) -> None:
    """Store the user's last shared location in the profile."""
    init_db()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO profile (id, last_lat, last_lon, last_location_accuracy, last_location_at)
            VALUES (1, :lat, :lon, :accuracy, :at)
            ON CONFLICT(id) DO UPDATE SET
                last_lat = excluded.last_lat,
                last_lon = excluded.last_lon,
                last_location_accuracy = excluded.last_location_accuracy,
                last_location_at = excluded.last_location_at
            """,
            {
                "lat": float(lat),
                "lon": float(lon),
                "accuracy": float(accuracy) if accuracy is not None else None,
                "at": now_iso(),
            },
        )


# --------------------------------------------------------------------------- #
# Daily logs
# --------------------------------------------------------------------------- #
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


def upsert_watch_log(day: str, values: dict[str, Any]) -> bool:
    """Fill missing watch metrics for a day without overwriting manual data.

    Returns ``True`` when the row was created or a field actually changed.
    """
    init_db()
    clean = {field: values.get(field) for field in WATCH_FIELDS}
    if all(_is_blank(value) for value in clean.values()):
        return False

    existing = get_log(day)
    if existing is not None:
        if all(
            _is_blank(clean[field]) or not _is_blank(existing.get(field))
            for field in WATCH_FIELDS
        ):
            return False

    fields = [field for field in WATCH_FIELDS if not _is_blank(clean[field])]
    updates = ", ".join(f"{field} = COALESCE(logs.{field}, excluded.{field})" for field in fields)
    with connect() as conn:
        conn.execute(
            f"""
            INSERT INTO logs (day, {", ".join(fields)})
            VALUES (:day, {", ".join(":" + field for field in fields)})
            ON CONFLICT(day) DO UPDATE SET
                {updates},
                updated_at = datetime('now')
            """,
            {"day": day, **clean},
        )
    return True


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


# --------------------------------------------------------------------------- #
# Emergency contacts
# --------------------------------------------------------------------------- #
def list_contacts(active_only: bool = False) -> list[dict[str, Any]]:
    """Return contacts ordered by priority, then name."""
    init_db()
    query = "SELECT * FROM contacts"
    if active_only:
        query += " WHERE active = 1"
    query += " ORDER BY priority ASC, name COLLATE NOCASE ASC, id ASC"
    with connect() as conn:
        rows = conn.execute(query).fetchall()
    return [dict(row) for row in rows]


def get_contact(contact_id: int) -> dict[str, Any] | None:
    init_db()
    with connect() as conn:
        row = conn.execute("SELECT * FROM contacts WHERE id = ?", (contact_id,)).fetchone()
    return dict(row) if row is not None else None


def save_contact(values: dict[str, Any]) -> int:
    """Insert a new contact or update an existing one. Returns its id."""
    init_db()
    payload = {
        "id": values.get("id"),
        "name": (values.get("name") or "").strip(),
        "relationship": (values.get("relationship") or "").strip(),
        "phone": (values.get("phone") or "").strip(),
        "email": (values.get("email") or "").strip(),
        "priority": int(values.get("priority") or 1),
        "notify_sms": int(bool(values.get("notify_sms", True))),
        "notify_email": int(bool(values.get("notify_email", True))),
        "active": int(bool(values.get("active", True))),
    }
    if not payload["name"]:
        raise ValueError("A contact needs a name.")
    if not payload["phone"] and not payload["email"]:
        raise ValueError("A contact needs a phone number or an email address.")

    with connect() as conn:
        if payload["id"] is None:
            cursor = conn.execute(
                """
                INSERT INTO contacts
                    (name, relationship, phone, email, priority,
                     notify_sms, notify_email, active)
                VALUES
                    (:name, :relationship, :phone, :email, :priority,
                     :notify_sms, :notify_email, :active)
                """,
                payload,
            )
            return int(cursor.lastrowid)
        conn.execute(
            """
            UPDATE contacts SET
                name = :name,
                relationship = :relationship,
                phone = :phone,
                email = :email,
                priority = :priority,
                notify_sms = :notify_sms,
                notify_email = :notify_email,
                active = :active
            WHERE id = :id
            """,
            payload,
        )
        return int(payload["id"])


def delete_contact(contact_id: int) -> None:
    init_db()
    with connect() as conn:
        conn.execute("DELETE FROM contacts WHERE id = ?", (contact_id,))


def count_active_contacts() -> int:
    init_db()
    with connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS total FROM contacts WHERE active = 1"
        ).fetchone()
    return int(row["total"])


# --------------------------------------------------------------------------- #
# Check-ins
# --------------------------------------------------------------------------- #
def record_checkin(day: str, note: str = "") -> None:
    init_db()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO checkins (day, checked_in_at, note)
            VALUES (?, ?, ?)
            ON CONFLICT(day) DO UPDATE SET
                checked_in_at = excluded.checked_in_at,
                note = excluded.note
            """,
            (day, now_iso(), note.strip()),
        )


def get_checkin(day: str) -> dict[str, Any] | None:
    init_db()
    with connect() as conn:
        row = conn.execute("SELECT * FROM checkins WHERE day = ?", (day,)).fetchone()
    return dict(row) if row is not None else None


def list_checkins(limit: int = 30) -> list[dict[str, Any]]:
    init_db()
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM checkins ORDER BY day DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(row) for row in rows]


# --------------------------------------------------------------------------- #
# Devices and sync audit
# --------------------------------------------------------------------------- #
def get_device(provider: str) -> dict[str, Any] | None:
    init_db()
    with connect() as conn:
        row = conn.execute("SELECT * FROM devices WHERE provider = ?", (provider,)).fetchone()
    return dict(row) if row is not None else None


def list_devices() -> list[dict[str, Any]]:
    init_db()
    with connect() as conn:
        rows = conn.execute("SELECT * FROM devices ORDER BY provider").fetchall()
    return [dict(row) for row in rows]


def save_device(provider: str, values: dict[str, Any]) -> None:
    """Insert or update a device connection without exposing secrets in the UI."""
    init_db()
    payload = {
        "provider": provider,
        "display_name": values.get("display_name", provider.title()),
        "status": values.get("status", "connected"),
        "external_user_id": values.get("external_user_id"),
        "access_token": values.get("access_token"),
        "refresh_token": values.get("refresh_token"),
        "token_expires_at": values.get("token_expires_at"),
        "last_sync_at": values.get("last_sync_at"),
        "last_error": values.get("last_error"),
        "metadata": json.dumps(values["metadata"])
        if isinstance(values.get("metadata"), (dict, list))
        else values.get("metadata"),
    }
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO devices
                (provider, display_name, status, external_user_id, access_token,
                 refresh_token, token_expires_at, last_sync_at, last_error, metadata)
            VALUES
                (:provider, :display_name, :status, :external_user_id, :access_token,
                 :refresh_token, :token_expires_at, :last_sync_at, :last_error, :metadata)
            ON CONFLICT(provider) DO UPDATE SET
                display_name = excluded.display_name,
                status = excluded.status,
                external_user_id = excluded.external_user_id,
                access_token = excluded.access_token,
                refresh_token = excluded.refresh_token,
                token_expires_at = excluded.token_expires_at,
                last_sync_at = excluded.last_sync_at,
                last_error = excluded.last_error,
                metadata = excluded.metadata
            """,
            payload,
        )


def update_device(provider: str, **values: Any) -> None:
    """Update selected device fields, keeping the rest unchanged."""
    if not values:
        return
    existing = get_device(provider)
    if existing is None:
        save_device(provider, values)
        return
    merged = {**existing, **values}
    if isinstance(merged.get("metadata"), (dict, list)):
        merged["metadata"] = json.dumps(merged["metadata"])
    save_device(provider, merged)


def delete_device(provider: str) -> None:
    init_db()
    with connect() as conn:
        conn.execute("DELETE FROM devices WHERE provider = ?", (provider,))


def record_sync(provider: str, days_updated: int, detail: str = "") -> None:
    init_db()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO device_syncs (provider, synced_at, days_updated, detail)
            VALUES (?, ?, ?, ?)
            """,
            (provider, now_iso(), days_updated, detail),
        )


def list_syncs(limit: int = 20) -> list[dict[str, Any]]:
    init_db()
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM device_syncs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(row) for row in rows]


# --------------------------------------------------------------------------- #
# Alerts
# --------------------------------------------------------------------------- #
def record_alert(
    *,
    kind: str,
    message: str,
    severity: str = "warning",
    dedup_key: str | None = None,
    channels: str = "",
    recipients: str = "",
    status: str = "pending",
) -> int | None:
    """Store an alert once per dedup key.

    Returns the new alert id, or ``None`` when the key already exists so the
    caller does not send the same alert twice.
    """
    init_db()
    with connect() as conn:
        cursor = conn.execute(
            """
            INSERT OR IGNORE INTO alert_events
                (created_at, kind, severity, message, dedup_key,
                 channels, recipients, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now_iso(),
                kind,
                severity,
                message,
                dedup_key,
                channels,
                recipients,
                status,
            ),
        )
        if cursor.rowcount == 0:
            return None
        return int(cursor.lastrowid)


def update_alert_delivery(
    alert_id: int,
    *,
    status: str,
    error: str | None = None,
    sent_at: str | None = None,
    channels: str | None = None,
    recipients: str | None = None,
) -> None:
    init_db()
    with connect() as conn:
        conn.execute(
            """
            UPDATE alert_events
            SET status = ?, error = ?, sent_at = ?,
                channels = COALESCE(?, channels),
                recipients = COALESCE(?, recipients)
            WHERE id = ?
            """,
            (status, error, sent_at, channels, recipients, alert_id),
        )


def list_alerts(limit: int = 50) -> list[dict[str, Any]]:
    init_db()
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM alert_events ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(row) for row in rows]


def latest_alert(kind: str) -> dict[str, Any] | None:
    init_db()
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM alert_events WHERE kind = ? ORDER BY id DESC LIMIT 1",
            (kind,),
        ).fetchone()
    return dict(row) if row is not None else None
