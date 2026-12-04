"""Tests for the emergency rule engine."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import alerts  # noqa: E402
import db  # noqa: E402

DAY = date(2026, 12, 2)


class AlertTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.db_file = Path(self.tempdir.name) / "carolits-alerts.db"
        self.env = patch.dict(
            os.environ,
            {
                "CAROLITS_DB": str(self.db_file),
                "CAROLITS_ALERTS_LIVE": "0",
            },
        )
        self.env.start()
        db.init_db()
        db.save_profile(
            {
                **db.get_profile(),
                "name": "Ada",
                "monitor_enabled": 1,
                "checkin_enabled": 1,
                "checkin_deadline": "20:00",
                "alert_cooldown_hours": 12,
                "notify_vitals": 1,
                "hr_min": 45,
                "hr_max": 110,
                "sleep_min_h": 5.0,
                "emergency_note": "Please call first.",
            }
        )
        db.save_contact(
            {
                "name": "Grace",
                "relationship": "Sister",
                "phone": "+254700123456",
                "email": "grace@example.com",
                "priority": 1,
                "notify_sms": True,
                "notify_email": True,
                "active": True,
            }
        )

    def tearDown(self) -> None:
        self.env.stop()
        self.tempdir.cleanup()


class CheckinTest(AlertTestBase):
    def test_overdue_checkin_is_detected_and_alerts_once(self) -> None:
        now = datetime(2026, 12, 2, 21, 0)
        state = alerts.checkin_state(today=DAY, now=now)
        self.assertTrue(state["overdue"])
        self.assertFalse(state["checked_in"])

        with patch("notifications.send_sms") as sms, patch(
            "notifications.send_email"
        ) as email:
            first = alerts.evaluate_rules(now=now)
            second = alerts.evaluate_rules(now=now)

        self.assertEqual(len(first), 1)
        self.assertEqual(first[0]["kind"], "missed_checkin")
        self.assertEqual(first[0]["status"], "simulated")
        self.assertEqual(second, [])
        sms.assert_not_called()
        email.assert_not_called()

        recorded = db.list_alerts()
        self.assertEqual(len(recorded), 1)
        self.assertEqual(recorded[0]["status"], "simulated")

    def test_recording_a_checkin_clears_overdue_state(self) -> None:
        now = datetime(2026, 12, 2, 19, 0)
        db.record_checkin(DAY.isoformat(), "All good")

        state = alerts.checkin_state(today=DAY, now=now)

        self.assertTrue(state["checked_in"])
        self.assertFalse(state["overdue"])
        self.assertEqual(alerts.evaluate_rules(now=now), [])

    def test_monitoring_off_blocks_automatic_alerts(self) -> None:
        db.save_profile({**db.get_profile(), "monitor_enabled": 0})
        now = datetime(2026, 12, 2, 21, 0)

        self.assertEqual(alerts.evaluate_rules(now=now), [])
        self.assertEqual(db.list_alerts(), [])


class VitalsTest(AlertTestBase):
    def test_out_of_range_vitals_alert_once(self) -> None:
        db.upsert_log(
            DAY.isoformat(),
            {"resting_hr": 132, "sleep_h": 3.0},
        )
        now = datetime(2026, 12, 2, 10, 0)

        with patch("notifications.send_sms"), patch("notifications.send_email"):
            first = alerts.evaluate_rules(now=now)
            second = alerts.evaluate_rules(now=now)

        self.assertEqual(len(first), 1)
        self.assertEqual(first[0]["kind"], "vitals")
        self.assertEqual(second, [])
        self.assertIn("heart rate is high", db.list_alerts()[0]["message"])
        self.assertIn("sleep was only 3.0 hours", db.list_alerts()[0]["message"])


class SosTest(AlertTestBase):
    def test_sos_is_recorded_and_message_contains_context(self) -> None:
        now = datetime(2026, 12, 2, 12, 30)
        result = alerts.send_sos(
            detail="I have fallen and cannot get up.",
            now=now,
        )

        assert result is not None
        self.assertEqual(result["status"], "simulated")
        self.assertIn("fallen", result["message"])
        self.assertIn("Please call first.", result["message"])
        self.assertEqual(db.latest_alert("sos")["status"], "simulated")

    def test_live_flag_is_required_before_providers_are_called(self) -> None:
        now = datetime(2026, 12, 2, 12, 30)
        with patch("notifications.send_sms") as sms, patch(
            "notifications.send_email"
        ) as email:
            alerts.send_sos(now=now)

        sms.assert_not_called()
        email.assert_not_called()


class VoiceCommandTest(AlertTestBase):
    def test_distress_phrase_duress_code_and_words_trigger_sos(self) -> None:
        db.save_profile(
            {
                **db.get_profile(),
                "distress_phrase": "i am in danger",
                "duress_code": "mango45",
            }
        )

        self.assertEqual(alerts.voice_intent("I AM IN DANGER, help"), "sos")
        self.assertEqual(alerts.voice_intent("mango45"), "sos")
        self.assertEqual(alerts.voice_intent("I'm in danger"), "sos")
        self.assertIsNone(alerts.voice_intent("what is the weather"))
        self.assertIsNone(alerts.voice_intent(""))

    def test_voice_alert_is_recorded_with_location(self) -> None:
        db.save_location(-1.2921, 36.8219, 10.0)

        result = alerts.send_voice_alert("I am in danger", now=datetime(2026, 12, 2, 12, 30))

        assert result is not None
        self.assertEqual(result["kind"], "sos")
        self.assertEqual(result["status"], "simulated")
        self.assertIn("maps.google.com", result["message"])
        self.assertIn("voice command", result["message"])
        recorded = db.list_alerts()[0]
        self.assertEqual(recorded["channels"], "sms, email")
        self.assertIn("Grace", recorded["recipients"])

    def test_unrecognized_voice_does_not_record_an_alert(self) -> None:
        self.assertIsNone(alerts.send_voice_alert("play some music"))
        self.assertEqual(db.list_alerts(), [])


if __name__ == "__main__":
    unittest.main()
