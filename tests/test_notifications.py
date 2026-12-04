"""Tests for safe alert delivery and masking."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import notifications  # noqa: E402

CONTACT = {
    "name": "Ada",
    "phone": "+254700123456",
    "email": "ada@example.com",
    "notify_sms": 1,
    "notify_email": 1,
}


class MaskingTest(unittest.TestCase):
    def test_phone_and_email_are_masked(self) -> None:
        self.assertEqual(notifications.mask_phone("+254700123456"), "+***3456")
        self.assertEqual(notifications.mask_phone("0700123456"), "***3456")
        self.assertEqual(notifications.mask_email("ada@example.com"), "a***@example.com")
        self.assertEqual(
            notifications.mask_contact(CONTACT),
            "Ada · +***3456 · a***@example.com",
        )


class DeliveryTest(unittest.TestCase):
    def test_simulation_never_calls_the_providers(self) -> None:
        with patch.dict(os.environ, {"CAROLITS_ALERTS_LIVE": "0"}), patch(
            "notifications.send_sms"
        ) as sms, patch("notifications.send_email") as email:
            result = notifications.deliver([CONTACT], message="Help")

        sms.assert_not_called()
        email.assert_not_called()
        self.assertEqual(result.status, "simulated")
        self.assertEqual(result.channels, ["sms", "email"])
        self.assertEqual(result.recipients, ["Ada · +***3456 · a***@example.com"])

    def test_live_delivery_uses_every_enabled_channel(self) -> None:
        env = {
            "CAROLITS_ALERTS_LIVE": "1",
            "CAROLITS_TWILIO_ACCOUNT_SID": "AC123",
            "CAROLITS_TWILIO_AUTH_TOKEN": "secret",
            "CAROLITS_TWILIO_FROM": "+10000000000",
            "CAROLITS_SMTP_HOST": "smtp.example.com",
            "CAROLITS_SMTP_FROM": "carolits@example.com",
        }
        with patch.dict(os.environ, env), patch(
            "notifications.send_sms", return_value=(True, None)
        ) as sms, patch(
            "notifications.send_email", return_value=(True, None)
        ) as email:
            result = notifications.deliver([CONTACT], message="Help")

        self.assertEqual(result.status, "sent")
        sms.assert_called_once_with("+254700123456", "Help")
        email.assert_called_once()
        self.assertIsNone(result.error_text)

    def test_no_contacts_is_not_a_delivery(self) -> None:
        result = notifications.deliver([], message="Help")
        self.assertEqual(result.status, "no_contacts")


if __name__ == "__main__":
    unittest.main()
