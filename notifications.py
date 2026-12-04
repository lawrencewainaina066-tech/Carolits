"""Emergency message delivery for Carolits.

Messages are **never** sent unless ``CAROLITS_ALERTS_LIVE`` is set to a truthy
value. Until then every alert is recorded in the local outbox as a simulation,
so the app is safe to explore without accidentally messaging anyone.

Live SMS uses Twilio:

    CAROLITS_TWILIO_ACCOUNT_SID
    CAROLITS_TWILIO_AUTH_TOKEN
    CAROLITS_TWILIO_FROM        (a phone number or an MG... messaging service)

Live email uses SMTP:

    CAROLITS_SMTP_HOST
    CAROLITS_SMTP_PORT          (defaults to 587)
    CAROLITS_SMTP_USER
    CAROLITS_SMTP_PASSWORD
    CAROLITS_SMTP_FROM
    CAROLITS_SMTP_TLS           (defaults to true)

Keep these values in the environment, never in the repository.
"""

from __future__ import annotations

import os
import smtplib
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Any

import requests

TRUTHY = {"1", "true", "yes", "on"}

TWILIO_URL = "https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _flag(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in TRUTHY


def live_enabled() -> bool:
    """Whether real messages may be sent."""
    return _flag("CAROLITS_ALERTS_LIVE", False)


def sms_configured() -> bool:
    return all(
        _env(name)
        for name in (
            "CAROLITS_TWILIO_ACCOUNT_SID",
            "CAROLITS_TWILIO_AUTH_TOKEN",
            "CAROLITS_TWILIO_FROM",
        )
    )


def email_configured() -> bool:
    return bool(_env("CAROLITS_SMTP_HOST") and _env("CAROLITS_SMTP_FROM"))


def notification_status() -> dict[str, Any]:
    """Return a small, UI-friendly snapshot of the delivery configuration."""
    live = live_enabled()
    return {
        "live": live,
        "mode": "live" if live else "simulation",
        "sms_configured": sms_configured(),
        "email_configured": email_configured(),
        "smtp_tls": _flag("CAROLITS_SMTP_TLS", True),
    }


def mask_phone(phone: str) -> str:
    digits = "".join(ch for ch in phone if ch.isdigit())
    if len(digits) <= 4:
        return "***" if digits else ""
    return f"+***{digits[-4:]}" if phone.strip().startswith("+") else f"***{digits[-4:]}"


def mask_email(email: str) -> str:
    if "@" not in email:
        return "***"
    local, domain = email.split("@", 1)
    return f"{local[:1]}***@{domain}"


def mask_contact(contact: dict[str, Any]) -> str:
    parts = [contact.get("name") or "Contact"]
    if contact.get("phone"):
        parts.append(mask_phone(contact["phone"]))
    if contact.get("email"):
        parts.append(mask_email(contact["email"]))
    return " · ".join(parts)


@dataclass
class DeliveryResult:
    status: str
    channels: list[str] = field(default_factory=list)
    recipients: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def channels_text(self) -> str:
        return ", ".join(self.channels) if self.channels else "none"

    @property
    def recipients_text(self) -> str:
        return ", ".join(self.recipients) if self.recipients else "none"

    @property
    def error_text(self) -> str | None:
        return "; ".join(self.errors) if self.errors else None


def send_sms(to: str, body: str) -> tuple[bool, str | None]:
    """Send one SMS through Twilio. Returns ``(ok, error)``."""
    sid = _env("CAROLITS_TWILIO_ACCOUNT_SID")
    token = _env("CAROLITS_TWILIO_AUTH_TOKEN")
    sender = _env("CAROLITS_TWILIO_FROM")
    if not (sid and token and sender):
        return False, "Twilio is not configured."

    data: dict[str, str] = {"To": to, "Body": body}
    if sender.upper().startswith("MG"):
        data["MessagingServiceSid"] = sender
    else:
        data["From"] = sender

    try:
        response = requests.post(
            TWILIO_URL.format(sid=sid),
            auth=(sid, token),
            data=data,
            timeout=20,
        )
    except requests.RequestException as exc:
        return False, f"SMS request failed: {exc}"

    if response.status_code >= 400:
        return False, f"Twilio returned {response.status_code}: {response.text[:200]}"
    return True, None


def send_email(to: str, subject: str, body: str) -> tuple[bool, str | None]:
    """Send one email over SMTP. Returns ``(ok, error)``."""
    host = _env("CAROLITS_SMTP_HOST")
    sender = _env("CAROLITS_SMTP_FROM")
    if not (host and sender):
        return False, "Email is not configured."

    try:
        port = int(_env("CAROLITS_SMTP_PORT", "587"))
    except ValueError:
        port = 587
    user = _env("CAROLITS_SMTP_USER")
    password = _env("CAROLITS_SMTP_PASSWORD")
    use_tls = _flag("CAROLITS_SMTP_TLS", True)

    message = EmailMessage()
    message["From"] = sender
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)

    try:
        with smtplib.SMTP(host, port, timeout=20) as server:
            if use_tls:
                server.starttls()
            if user:
                server.login(user, password)
            server.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        return False, f"Email failed: {exc}"
    return True, None


def deliver(
    contacts: list[dict[str, Any]],
    *,
    message: str,
    subject: str = "Carolits emergency alert",
) -> DeliveryResult:
    """Deliver a message to every active channel of every contact.

    In simulation mode nothing leaves the machine. The returned result still
    lists the channels and masked recipients that *would* have been used.
    """
    result = DeliveryResult(status="simulated")
    if not contacts:
        result.status = "no_contacts"
        result.errors.append("No active emergency contacts.")
        return result

    live = live_enabled()

    for contact in contacts:
        result.recipients.append(mask_contact(contact))
        if contact.get("notify_sms") and contact.get("phone"):
            result.channels.append("sms")
            if live:
                ok, error = send_sms(contact["phone"], message)
                if not ok and error:
                    result.errors.append(f"{contact.get('name', 'Contact')} SMS: {error}")
        if contact.get("notify_email") and contact.get("email"):
            result.channels.append("email")
            if live:
                ok, error = send_email(contact["email"], subject, message)
                if not ok and error:
                    result.errors.append(
                        f"{contact.get('name', 'Contact')} email: {error}"
                    )

    result.channels = list(dict.fromkeys(result.channels))
    if not live:
        result.status = "simulated"
    elif not result.channels:
        result.status = "no_channels"
        result.errors.append("Contacts have no usable phone number or email.")
    elif len(result.errors) == len(result.channels):
        result.status = "failed"
    elif result.errors:
        result.status = "partial"
    else:
        result.status = "sent"
    return result
