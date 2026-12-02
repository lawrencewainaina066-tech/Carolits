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


class AppTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.db_file = Path(self.tempdir.name) / "carolits-ui.db"
        self.env = patch.dict(os.environ, {"CAROLITS_DB": str(self.db_file)})
        self.env.start()
        db.init_db()

    def tearDown(self) -> None:
        self.env.stop()
        self.tempdir.cleanup()

    def run_app(self) -> AppTest:
        return AppTest.from_file(str(APP), default_timeout=20).run()


class EmptyStateTest(AppTestBase):
    def test_empty_dashboard_offers_demo_data(self) -> None:
        at = self.run_app()

        self.assertFalse(at.exception)
        self.assertEqual(at.title[0].value, "Carolits")
        self.assertEqual(len(at.tabs), 4)
        self.assertTrue(at.info)
        self.assertEqual(len(at.echarts_chart), 0)

    def test_demo_button_fills_the_dashboard(self) -> None:
        at = self.run_app()
        at.button[0].click().run()

        self.assertFalse(at.exception)
        self.assertEqual(len(at.echarts_chart), 5)
        self.assertGreaterEqual(len(at.metric), 8)
        self.assertEqual(len(at.progress), 4)
        self.assertGreaterEqual(len(db.list_logs()), 14)


class LogFormTest(AppTestBase):
    def test_saving_a_day_updates_the_dashboard(self) -> None:
        at = self.run_app()

        at.number_input(key=f"weight_{TODAY_ISO}").set_value(72.4)
        at.number_input(key=f"calories_{TODAY_ISO}").set_value(2100)
        at.number_input(key=f"water_{TODAY_ISO}").set_value(2.5)
        at.number_input(key=f"sleep_{TODAY_ISO}").set_value(7.5)
        at.number_input(key=f"steps_{TODAY_ISO}").set_value(9000)
        at.number_input(key=f"workout_{TODAY_ISO}").set_value(30)
        at.number_input(key=f"hr_{TODAY_ISO}").set_value(61)
        at.form_submit_button[0].click().run()

        self.assertFalse(at.exception)
        log = db.get_log(TODAY_ISO)
        assert log is not None
        self.assertEqual(log["weight_kg"], 72.4)
        self.assertEqual(log["calories"], 2100)
        self.assertEqual(log["steps"], 9000)
        self.assertEqual(log["workout_min"], 30)
        self.assertEqual(log["resting_hr"], 61)

        self.assertEqual(at.metric[0].value, "72.4 kg")
        self.assertEqual(at.metric[2].value, "2,100 kcal")
        self.assertEqual(len(at.echarts_chart), 5)


class SettingsTest(AppTestBase):
    def test_height_unlocks_bmi(self) -> None:
        db.upsert_log(TODAY_ISO, {"weight_kg": 70.0})
        at = self.run_app()

        # The log form has seven number inputs; height is the second settings input.
        at.number_input[8].set_value(170.0)
        at.form_submit_button[1].click().run()

        self.assertFalse(at.exception)
        self.assertEqual(db.get_profile()["height_cm"], 170.0)
        self.assertEqual(at.metric[1].value, "24.2")


class HistoryTest(AppTestBase):
    def open_history(self, at: AppTest) -> AppTest:
        """Select the History tab, which renders lazily."""
        at.session_state["main_tabs"] = ":material/history: History"
        return at.run()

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


if __name__ == "__main__":
    unittest.main()
