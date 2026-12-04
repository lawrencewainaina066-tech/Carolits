"""Emergency rules and alert delivery for Carolits.

The rules are deliberately simple and explainable:

* ``sos``            — the user pressed the emergency button.
* ``missed_checkin`` — the daily check-in deadline passed without a check-in.
* ``vitals``         — today's resting heart rate or sleep is outside the
                       ranges configured in the profile.
* ``test``           — a manual test from the Emergency tab.

Voice commands and typed duress codes trigger the same ``sos`` alert, with the
transcript noted in the message.

Each automated alert is stored once per dedup key, so a worker that runs every
minute cannot send the same message twice.

Voice commands are interpreted locally with simple, explainable rules. They are
never sent to an AI service, and the app never contacts emergency services
directly: it messages your contacts and shows a call button for the local number
you choose.
"""

from __future__ import annotations

import time as time_module
from datetime import date, datetime, time, timedelta
from typing import Any, Iterable

import db
import notifications

VOICE_SOS_WORDS = (
    "sos",
    "help",
    "danger",
    "in danger",
    "emergency",
    "attack",
    "please help",
    "call for help",
)


def voice_intent(text: str, profile: dict[str, Any] | None = None) -> str | None:
    """Return ``"sos"`` when a transcript matches the user's distress rules.

    The configured distress phrase (anywhere in the sentence) and duress code
    (exact match) take priority; otherwise a few clear English SOS words work.
    Matching is local and case-insensitive.
    """
    transcript = (text or "").strip().lower()
    if not transcript:
        return None
    profile = profile or db.get_profile()
    phrase = (profile.get("distress_phrase") or "").strip().lower()
    code = (profile.get("duress_code") or "").strip().lower()
    if phrase and phrase in transcript:
        return "sos"
    if code and transcript == code:
        return "sos"
    if any(word in transcript for word in VOICE_SOS_WORDS):
        return "sos"
    return None


def _profile_name(profile: dict[str, Any]) -> str:
    return (profile.get("name") or "").strip() or "The Carolits user"


def _last_known(logs: Iterable[dict[str, Any]]) -> str:
    latest = next((log for log in logs if log), None)
    if not latest:
        return "No recent readings."
    parts: list[str] = []
    if latest.get("weight_kg"):
        parts.append(f"weight {latest['weight_kg']:.1f} kg")
    if latest.get("resting_hr"):
        parts.append(f"resting HR {int(latest['resting_hr'])} bpm")
    if latest.get("sleep_h"):
        parts.append(f"sleep {latest['sleep_h']:.1f} h")
    if latest.get("steps"):
        parts.append(f"{int(latest['steps']):,} steps")
    if not parts:
        return "No recent readings."
    return f"Latest readings ({latest.get('day', 'unknown day')}): " + ", ".join(parts) + "."


def location_text(profile: dict[str, Any]) -> str:
    """Describe the last shared location with a tappable map link."""
    if not profile.get("share_location"):
        return ""
    lat, lon = profile.get("last_lat"), profile.get("last_lon")
    if lat is None or lon is None:
        return ""
    accuracy = profile.get("last_location_accuracy")
    precision = f" (about {float(accuracy):.0f} m accuracy)" if accuracy else ""
    when = profile.get("last_location_at") or "time unknown"
    return (
        f"Last shared location{precision}: {float(lat):.6f}, {float(lon):.6f}. "
        f"Map: https://maps.google.com/?q={float(lat):.6f},{float(lon):.6f} "
        f"(shared {when})."
    )


def build_message(
    profile: dict[str, Any],
    *,
    reason: str,
    detail: str = "",
    logs: list[dict[str, Any]] | None = None,
    now: datetime | None = None,
) -> str:
    """Build the same plain-text message for SMS and email."""
    moment = now or datetime.now()
    lines = [
        f"Carolits safety alert for {_profile_name(profile)}.",
        "",
        reason,
    ]
    if detail:
        lines.extend(["", detail])
    lines.extend(["", f"Time: {moment:%A %d %B %Y, %H:%M}."])
    location = location_text(profile)
    if location:
        lines.extend(["", location])
    if logs:
        lines.append(_last_known(logs))
    note = (profile.get("emergency_note") or "").strip()
    if note:
        lines.extend(["", f"Message from {_profile_name(profile)}: {note}"])
    lines.extend(
        [
            "",
            "This message was sent automatically by Carolits. "
            "Please contact them to confirm they are safe.",
        ]
    )
    return "\n".join(lines)


def _deliver(
    *,
    kind: str,
    severity: str,
    message: str,
    dedup_key: str,
    contacts: list[dict[str, Any]],
    now: datetime,
) -> dict[str, Any] | None:
    """Record an alert once, deliver it, and return a result dictionary."""
    alert_id = db.record_alert(
        kind=kind,
        severity=severity,
        message=message,
        dedup_key=dedup_key,
        status="pending",
    )
    if alert_id is None:
        return None

    result = notifications.deliver(
        contacts,
        message=message,
        subject=f"Carolits safety alert: {kind.replace('_', ' ')}",
    )
    db.update_alert_delivery(
        alert_id,
        status=result.status,
        error=result.error_text,
        sent_at=now.isoformat(timespec="seconds") if result.status == "sent" else None,
        channels=result.channels_text,
        recipients=result.recipients_text,
    )
    return {
        "id": alert_id,
        "kind": kind,
        "severity": severity,
        "message": message,
        "status": result.status,
        "channels": result.channels_text,
        "recipients": result.recipients_text,
        "errors": result.error_text,
        "created_at": now.isoformat(timespec="seconds"),
    }


def send_sos(
    *,
    profile: dict[str, Any] | None = None,
    logs: list[dict[str, Any]] | None = None,
    detail: str = "",
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """Send an immediate SOS to every active contact."""
    moment = now or datetime.now()
    profile = profile or db.get_profile()
    logs = logs if logs is not None else db.list_logs(limit=1)
    contacts = db.list_contacts(active_only=True)
    message = build_message(
        profile,
        reason="An emergency alert was triggered from the Carolits app.",
        detail=detail,
        logs=logs,
        now=moment,
    )
    return _deliver(
        kind="sos",
        severity="critical",
        message=message,
        dedup_key=f"sos:{moment.isoformat(timespec='seconds')}",
        contacts=contacts,
        now=moment,
    )


def send_test(
    *,
    profile: dict[str, Any] | None = None,
    logs: list[dict[str, Any]] | None = None,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """Send a clearly-labelled test message to every active contact."""
    moment = now or datetime.now()
    profile = profile or db.get_profile()
    logs = logs if logs is not None else db.list_logs(limit=1)
    contacts = db.list_contacts(active_only=True)
    message = build_message(
        profile,
        reason="This is a TEST of the Carolits emergency contact system.",
        detail="No emergency has occurred. Please ignore this message.",
        logs=logs,
        now=moment,
    )
    return _deliver(
        kind="test",
        severity="info",
        message=message,
        dedup_key=f"test:{moment.isoformat(timespec='microseconds')}",
        contacts=contacts,
        now=moment,
    )


def send_voice_alert(
    transcript: str,
    *,
    profile: dict[str, Any] | None = None,
    logs: list[dict[str, Any]] | None = None,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """Turn a voice transcript into an SOS when its intent is distress.

    Returns ``None`` when the transcript is not a recognized distress command,
    so the caller can show "no alert sent" without writing to the outbox.
    """
    profile = profile or db.get_profile()
    if voice_intent(transcript, profile) != "sos":
        return None
    return send_sos(
        profile=profile,
        logs=logs,
        detail=f"Triggered by voice command: “{transcript.strip()}”.",
        now=now,
    )


def _parse_time(value: str) -> time:
    try:
        hour, minute = value.split(":", 1)
        return time(int(hour), int(minute))
    except (ValueError, AttributeError):
        return time(21, 0)


def _in_cooldown(kind: str, hours: int, now: datetime) -> bool:
    last = db.latest_alert(kind)
    if not last or hours <= 0:
        return False
    try:
        created = datetime.fromisoformat(last["created_at"])
    except (TypeError, ValueError):
        return False
    return now - created < timedelta(hours=hours)


def checkin_state(
    profile: dict[str, Any] | None = None,
    today: date | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Describe today's check-in progress for the UI and the rule engine."""
    profile = profile or db.get_profile()
    now = now or datetime.now()
    today = today or now.date()
    deadline = _parse_time(str(profile.get("checkin_deadline") or "21:00"))
    checkin = db.get_checkin(today.isoformat())
    due = now.time() >= deadline
    return {
        "enabled": bool(profile.get("checkin_enabled")),
        "deadline": deadline.strftime("%H:%M"),
        "checked_in": checkin is not None,
        "checked_in_at": checkin["checked_in_at"] if checkin else None,
        "due": due,
        "overdue": due and checkin is None,
        "monitor_enabled": bool(profile.get("monitor_enabled")),
    }


def evaluate_rules(
    *,
    now: datetime | None = None,
    profile: dict[str, Any] | None = None,
    logs: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Evaluate automated rules and send any alerts that are due."""
    moment = now or datetime.now()
    today = moment.date()
    profile = profile or db.get_profile()
    logs = logs if logs is not None else db.list_logs(limit=14)
    if not profile.get("monitor_enabled"):
        return []
    contacts = db.list_contacts(active_only=True)
    if not contacts:
        return []

    results: list[dict[str, Any]] = []
    cooldown = int(profile.get("alert_cooldown_hours") or 0)

    # Missed daily check-in -------------------------------------------------- #
    if profile.get("checkin_enabled"):
        state = checkin_state(profile, today=today, now=moment)
        if state["overdue"] and not _in_cooldown("missed_checkin", cooldown, moment):
            message = build_message(
                profile,
                reason=(
                    f"No safety check-in was recorded by {state['deadline']} today."
                ),
                detail="Please check on them when you can.",
                logs=logs,
                now=moment,
            )
            result = _deliver(
                kind="missed_checkin",
                severity="warning",
                message=message,
                dedup_key=f"missed_checkin:{today.isoformat()}",
                contacts=contacts,
                now=moment,
            )
            if result:
                results.append(result)

    # Out-of-range vitals ---------------------------------------------------- #
    if profile.get("notify_vitals"):
        today_log = next(
            (log for log in logs if log.get("day") == today.isoformat()), None
        )
        if today_log and not _in_cooldown("vitals", cooldown, moment):
            reasons: list[str] = []
            hr = today_log.get("resting_hr")
            hr_min = int(profile.get("hr_min") or 0)
            hr_max = int(profile.get("hr_max") or 0)
            if hr and hr_min and hr < hr_min:
                reasons.append(f"resting heart rate is low at {int(hr)} bpm")
            if hr and hr_max and hr > hr_max:
                reasons.append(f"resting heart rate is high at {int(hr)} bpm")
            sleep = today_log.get("sleep_h")
            sleep_min = float(profile.get("sleep_min_h") or 0)
            if sleep is not None and sleep_min and sleep < sleep_min:
                reasons.append(f"sleep was only {sleep:.1f} hours")

            if reasons:
                message = build_message(
                    profile,
                    reason="Today's readings are outside the expected range: "
                    + "; ".join(reasons)
                    + ".",
                    logs=logs,
                    now=moment,
                )
                result = _deliver(
                    kind="vitals",
                    severity="warning",
                    message=message,
                    dedup_key=f"vitals:{today.isoformat()}",
                    contacts=contacts,
                    now=moment,
                )
                if result:
                    results.append(result)

    return results


def monitor_loop(
    stop_event: Any,
    *,
    interval_seconds: int = 60,
    on_result: Any = None,
) -> None:
    """Run :func:`evaluate_rules` forever until ``stop_event`` is set."""
    while not stop_event.is_set():
        try:
            results = evaluate_rules()
            if results and on_result is not None:
                on_result(results)
        except Exception:  # noqa: BLE001 - a background monitor must not die
            pass
        time_module.sleep(interval_seconds)
