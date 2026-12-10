"""UI behavior tests for the Streamlit app."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from streamlit.testing.v1 import AppTest  # noqa: E402

import db  # noqa: E402

APP = Path(__file__).resolve().parents[1] / "app.py"
TODAY = date.today()
TODAY_ISO = TODAY.isoformat()

TAB_LABELS = {
    "dashboard": ":material/dashboard: Dashboard",
    "log": ":material/edit_note: Log a day",
    "watch": ":material/watch: Watch & sync",
    "emergency": ":material/emergency: Emergency",
    "history": ":material/history: History",
    "settings": ":material/settings: Settings",
}


class AppTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.db_file = Path(self.tempdir.name) / "carolits-ui.db"
        self.env = patch.dict(
            os.environ,
            {
                "CAROLITS_DB": str(self.db_file),
                "CAROLITS_ALERTS_LIVE": "0",
            },
        )
        self.env.start()
        db.init_db()

    def tearDown(self) -> None:
        self.env.stop()
        self.tempdir.cleanup()

    def run_app(self) -> AppTest:
        return AppTest.from_file(str(APP), default_timeout=20).run()

    def open_tab(self, at: AppTest, name: str) -> AppTest:
        """Select one tab. Only the selected tab's body is rendered."""
        at.session_state["main_tabs"] = TAB_LABELS[name]
        return at.run()


class EmptyStateTest(AppTestBase):
    def test_empty_dashboard_offers_demo_data(self) -> None:
        at = self.run_app()

        self.assertFalse(at.exception)
        self.assertEqual(at.title[0].value, "Carolits")
        self.assertEqual(len(at.tabs), 6)
        self.assertTrue(at.info)
        self.assertEqual(len(at.echarts_chart), 0)

    def test_unselected_tabs_are_not_rendered(self) -> None:
        at = self.run_app()

        # Other tabs' widgets should not exist until their tab is opened.
        with self.assertRaises(KeyError):
            at.button(key="demo_sync")

    def test_demo_button_fills_the_dashboard(self) -> None:
        at = self.run_app()
        at.button(key="load_demo_data").click().run()

        self.assertFalse(at.exception)
        self.assertEqual(len(at.echarts_chart), 5)
        self.assertGreaterEqual(len(at.metric), 8)
        self.assertEqual(len(at.progress), 4)
        self.assertGreaterEqual(len(db.list_logs()), 14)


class LogFormTest(AppTestBase):
    def test_saving_a_day_updates_the_dashboard(self) -> None:
        at = self.open_tab(self.run_app(), "log")

        at.number_input(key=f"weight_{TODAY_ISO}").set_value(72.4)
        at.number_input(key=f"calories_{TODAY_ISO}").set_value(2100)
        at.number_input(key=f"water_{TODAY_ISO}").set_value(2.5)
        at.number_input(key=f"sleep_{TODAY_ISO}").set_value(7.5)
        at.number_input(key=f"steps_{TODAY_ISO}").set_value(9000)
        at.number_input(key=f"workout_{TODAY_ISO}").set_value(30)
        at.number_input(key=f"hr_{TODAY_ISO}").set_value(61)
        at.form_submit_button(key="save_log").click().run()

        self.assertFalse(at.exception)
        log = db.get_log(TODAY_ISO)
        assert log is not None
        self.assertEqual(log["weight_kg"], 72.4)
        self.assertEqual(log["calories"], 2100)
        self.assertEqual(log["steps"], 9000)
        self.assertEqual(log["workout_min"], 30)
        self.assertEqual(log["resting_hr"], 61)

        at = self.open_tab(at, "dashboard")
        self.assertEqual(at.metric[0].value, "72.4 kg")
        self.assertEqual(at.metric[2].value, "2,100 kcal")
        self.assertEqual(len(at.echarts_chart), 5)


class SettingsTest(AppTestBase):
    def test_height_unlocks_bmi(self) -> None:
        db.upsert_log(TODAY_ISO, {"weight_kg": 70.0})
        at = self.open_tab(self.run_app(), "settings")

        at.number_input(key="profile_height").set_value(170.0)
        at.form_submit_button(key="save_profile").click().run()

        self.assertFalse(at.exception)
        self.assertEqual(db.get_profile()["height_cm"], 170.0)

        at = self.open_tab(at, "dashboard")
        self.assertEqual(at.metric[1].value, "24.2")


class HistoryTest(AppTestBase):
    def open_history(self, at: AppTest) -> AppTest:
        """Select the History tab, which renders lazily."""
        return self.open_tab(at, "history")

    def test_history_shows_logged_rows(self) -> None:
        db.upsert_log(TODAY_ISO, {"weight_kg": 70.0, "steps": 8000})
        at = self.open_history(self.run_app())

        self.assertFalse(at.exception)
        self.assertEqual(len(at.dataframe), 1)
        frame = at.dataframe[0].value
        self.assertEqual(len(frame), 1)
        self.assertIn("Weight (kg)", frame.columns)

    def test_delete_requires_confirmation(self) -> None:
        db.upsert_log(TODAY_ISO, {"steps": 8000})
        at = self.open_history(self.run_app())

        at.checkbox(key="confirm_delete").check().run()
        at.button(key="delete_entry").click().run()

        self.assertFalse(at.exception)
        self.assertIsNone(db.get_log(TODAY_ISO))


class WatchAndEmergencyTest(AppTestBase):
    def add_contact(self) -> int:
        return db.save_contact(
            {
                "name": "Ada",
                "relationship": "Sister",
                "phone": "+254700000000",
                "email": "ada@example.com",
                "priority": 1,
                "notify_sms": True,
                "notify_email": True,
                "active": True,
            }
        )

    def test_demo_watch_sync_fills_readings(self) -> None:
        at = self.open_tab(self.run_app(), "watch")

        at.button(key="demo_sync").click().run()

        self.assertFalse(at.exception)
        self.assertGreaterEqual(len(db.list_logs()), 7)
        self.assertIsNotNone(db.get_device("demo"))
        self.assertTrue(db.list_syncs())

    def test_saving_an_emergency_contact(self) -> None:
        at = self.open_tab(self.run_app(), "emergency")

        at.text_input(key="contact_name_new").set_value("Ada")
        at.text_input(key="contact_relationship_new").set_value("Sister")
        at.text_input(key="contact_phone_new").set_value("+254700000000")
        at.text_input(key="contact_email_new").set_value("ada@example.com")
        at.form_submit_button(key="save_contact").click().run()

        self.assertFalse(at.exception)
        contacts = db.list_contacts()
        self.assertEqual(len(contacts), 1)
        self.assertEqual(contacts[0]["name"], "Ada")
        self.assertEqual(contacts[0]["phone"], "+254700000000")

    def test_sos_is_simulated_and_recorded(self) -> None:
        self.add_contact()
        at = self.open_tab(self.run_app(), "emergency")

        with patch("notifications.send_sms") as sms, patch(
            "notifications.send_email"
        ) as email:
            at.checkbox(key="sos_confirm").check().run()
            at.button(key="sos_send").click().run()

        self.assertFalse(at.exception)
        sms.assert_not_called()
        email.assert_not_called()
        alerts = db.list_alerts()
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["kind"], "sos")
        self.assertEqual(alerts[0]["status"], "simulated")

    def test_check_in_is_recorded(self) -> None:
        db.save_profile({**db.get_profile(), "checkin_enabled": 1})
        at = self.open_tab(self.run_app(), "emergency")

        at.text_input(key="checkin_note").set_value("All good")
        at.button(key="checkin_button").click().run()

        self.assertFalse(at.exception)
        checkin = db.get_checkin(TODAY_ISO)
        assert checkin is not None
        self.assertEqual(checkin["note"], "All good")


if __name__ == "__main__":
    unittest.main()
