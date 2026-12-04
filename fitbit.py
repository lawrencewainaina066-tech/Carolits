"""Fitbit OAuth connection and cloud sync.

Fitbit is the first real watch provider because it exposes a documented web
API that a hosted Carolits server can reach. Configure it with:

    CAROLITS_FITBIT_CLIENT_ID
    CAROLITS_FITBIT_CLIENT_SECRET
    CAROLITS_BASE_URL=https://your-carolits-host.example

Register ``{CAROLITS_BASE_URL}/`` as the redirect URI in the Fitbit developer
console. The app reads the ``code`` query parameter when Fitbit redirects back,
exchanges it for tokens, and keeps the tokens in the local database.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import time as time_module
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import requests

import db
from sync_types import SyncResult

AUTHORIZE_URL = "https://www.fitbit.com/oauth2/authorize"
TOKEN_URL = "https://api.fitbit.com/oauth2/token"
DEFAULT_API_BASE = "https://api.fitbit.com"
SCOPES = "activity heartrate sleep profile weight"


class FitbitError(RuntimeError):
    """A Fitbit configuration or API error."""


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def client_id() -> str:
    return _env("CAROLITS_FITBIT_CLIENT_ID")


def client_secret() -> str:
    return _env("CAROLITS_FITBIT_CLIENT_SECRET")


def api_base() -> str:
    return _env("CAROLITS_FITBIT_API_BASE") or DEFAULT_API_BASE


def base_url() -> str:
    return (_env("CAROLITS_BASE_URL") or "http://localhost:8501").rstrip("/")


def redirect_uri() -> str:
    override = _env("CAROLITS_FITBIT_REDIRECT_URI")
    if override:
        return override
    return f"{base_url()}/"


def is_configured() -> bool:
    return bool(client_id() and client_secret())


def _state_signature(raw: str) -> str:
    return hmac.new(
        client_secret().encode("utf-8"),
        raw.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def new_state() -> str:
    """Create a short-lived, signed OAuth state value.

    Signing means the callback can be verified without keeping a server-side
    session alive across the redirect to Fitbit and back.
    """
    if not client_secret():
        raise FitbitError("Fitbit client credentials are not configured.")
    raw = f"{int(time_module.time())}.{secrets.token_urlsafe(12)}"
    return f"{raw}.{_state_signature(raw)}"


def verify_state(state: str | None, max_age_seconds: int = 900) -> bool:
    """Check that an OAuth state value was created by this server and is fresh."""
    if not state or not client_secret():
        return False
    parts = state.split(".")
    if len(parts) != 3:
        return False
    timestamp, nonce, signature = parts
    raw = f"{timestamp}.{nonce}"
    if not hmac.compare_digest(signature, _state_signature(raw)):
        return False
    try:
        created = int(timestamp)
    except ValueError:
        return False
    age = time_module.time() - created
    return 0 <= age <= max_age_seconds


def authorize_url(state: str) -> str:
    if not is_configured():
        raise FitbitError("Fitbit client credentials are not configured.")
    params = {
        "response_type": "code",
        "client_id": client_id(),
        "redirect_uri": redirect_uri(),
        "scope": SCOPES,
        "state": state,
        "expires_in": "604800",
    }
    return f"{AUTHORIZE_URL}?{urlencode(params)}"


def _basic_auth() -> str:
    raw = f"{client_id()}:{client_secret()}".encode("utf-8")
    return base64.b64encode(raw).decode("ascii")


def _token_request(data: dict[str, str]) -> dict[str, Any]:
    try:
        response = requests.post(
            TOKEN_URL,
            data=data,
            headers={
                "Authorization": f"Basic {_basic_auth()}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            timeout=20,
        )
    except requests.RequestException as exc:
        raise FitbitError(f"Could not reach Fitbit: {exc}") from exc

    if response.status_code >= 400:
        raise FitbitError(f"Fitbit token error {response.status_code}: {response.text[:200]}")
    try:
        return response.json()
    except ValueError as exc:
        raise FitbitError("Fitbit returned an unreadable token response.") from exc


def _save_tokens(token: dict[str, Any], *, status: str = "connected") -> None:
    expires_in = int(token.get("expires_in") or 3600)
    expires_at = (
        datetime.now() + timedelta(seconds=max(60, expires_in - 60))
    ).isoformat(timespec="seconds")
    db.save_device(
        "fitbit",
        {
            "display_name": "Fitbit",
            "status": status,
            "external_user_id": token.get("user_id"),
            "access_token": token.get("access_token"),
            "refresh_token": token.get("refresh_token"),
            "token_expires_at": expires_at,
            "metadata": {"scope": token.get("scope", SCOPES)},
        },
    )


def exchange_code(code: str) -> dict[str, Any]:
    """Exchange an OAuth authorization code for tokens."""
    token = _token_request(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri(),
        }
    )
    _save_tokens(token)
    return token


def refresh_tokens() -> dict[str, Any]:
    device = db.get_device("fitbit")
    if not device or not device.get("refresh_token"):
        raise FitbitError("No Fitbit refresh token. Reconnect Fitbit first.")
    token = _token_request(
        {"grant_type": "refresh_token", "refresh_token": device["refresh_token"]}
    )
    _save_tokens(token)
    return token


def access_token(force_refresh: bool = False) -> str:
    device = db.get_device("fitbit")
    if not device or not device.get("access_token"):
        raise FitbitError("Fitbit is not connected.")
    expires_at = device.get("token_expires_at")
    expired = False
    if expires_at:
        try:
            expired = datetime.fromisoformat(expires_at) <= datetime.now()
        except ValueError:
            expired = False
    if force_refresh or expired:
        token = refresh_tokens()
        return str(token["access_token"])
    return str(device["access_token"])


def _get(path: str, *, retry: bool = True) -> dict[str, Any]:
    token = access_token()
    try:
        response = requests.get(
            f"{api_base()}{path}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=25,
        )
    except requests.RequestException as exc:
        raise FitbitError(f"Could not reach Fitbit: {exc}") from exc

    if response.status_code == 401 and retry:
        access_token(force_refresh=True)
        return _get(path, retry=False)
    if response.status_code >= 400:
        raise FitbitError(f"Fitbit API error {response.status_code}: {response.text[:200]}")
    try:
        return response.json()
    except ValueError as exc:
        raise FitbitError("Fitbit returned an unreadable response.") from exc


def sync(days: int = 7, *, today: date | None = None) -> SyncResult:
    """Pull steps, sleep, resting heart rate, weight and active minutes."""
    result = SyncResult(provider="Fitbit")
    days = max(1, min(int(days), 30))
    end = today or date.today()
    start = end - timedelta(days=days - 1)
    start_iso, end_iso = start.isoformat(), end.isoformat()

    device = db.get_device("fitbit")
    if not device or not device.get("access_token"):
        result.error = "Fitbit is not connected yet."
        return result

    try:
        metrics: dict[str, dict[str, Any]] = defaultdict(dict)

        steps = _get(f"/1/user/-/activities/steps/date/{start_iso}/{end_iso}.json")
        for row in steps.get("activities-steps", []):
            if row.get("dateTime") and row.get("value") not in (None, ""):
                metrics[row["dateTime"]]["steps"] = int(float(row["value"]))

        heart = _get(f"/1/user/-/activities/heart/date/{start_iso}/{end_iso}.json")
        for row in heart.get("activities-heart", []):
            value = row.get("value") or {}
            resting = value.get("restingHeartRate")
            if row.get("dateTime") and resting:
                metrics[row["dateTime"]]["resting_hr"] = int(resting)

        sleep = _get(f"/1.2/user/-/sleep/date/{start_iso}/{end_iso}.json")
        sleep_minutes: dict[str, float] = defaultdict(float)
        for log in sleep.get("sleep", []):
            day = log.get("dateOfSleep") or str(log.get("startTime", ""))[:10]
            minutes = log.get("minutesAsleep")
            if day and minutes:
                sleep_minutes[day] += float(minutes)
        for day, minutes in sleep_minutes.items():
            metrics[day]["sleep_h"] = round(minutes / 60, 2)

        weight = _get(f"/1/user/-/body/log/weight/date/{start_iso}/{end_iso}.json")
        for row in weight.get("weight", []):
            if row.get("date") and row.get("weight"):
                metrics[row["date"]]["weight_kg"] = float(row["weight"])

        # Fitbit has no single range endpoint for active minutes, so use the
        # daily activity summary. A failure here should not lose the rest.
        for offset in range(days):
            day = (start + timedelta(days=offset)).isoformat()
            try:
                summary = _get(f"/1/user/-/activities/date/{day}.json")
            except FitbitError as exc:
                result.warnings.append(f"{day}: {exc}")
                continue
            data = summary.get("summary") or {}
            minutes = int(data.get("fairlyActiveMinutes") or 0) + int(
                data.get("veryActiveMinutes") or 0
            )
            if minutes:
                metrics[day]["workout_min"] = minutes

        for day, values in sorted(metrics.items()):
            if db.upsert_watch_log(day, values):
                result.days_updated += 1
        result.rows_seen = len(metrics)

        db.update_device(
            "fitbit",
            status="connected",
            last_sync_at=db.now_iso(),
            last_error=None,
        )
    except FitbitError as exc:
        result.error = str(exc)
        db.update_device("fitbit", status="error", last_error=str(exc))
    except Exception as exc:  # noqa: BLE001 - show a useful error in the UI
        result.error = f"Fitbit sync failed: {exc}"
        db.update_device("fitbit", status="error", last_error=result.error)

    return result.record()
