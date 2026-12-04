"""Tests for the SQLite persistence layer."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import db  # noqa: E402


class DatabaseTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.db_file = Path(self.tempdir.name) / "carolits-test.db"
        self.env = patch.dict(os.environ, {"CAROLITS_DB": str(self.db_file)})
        self.env.start()
        db.init_db()

    def tearDown(self) -> None:
        self.env.stop()
        self.tempdir.cleanup()

    def test_profile_defaults(self) -> None:
        profile = db.get_profile()
        self.assertEqual(profile["goal_calories"], 2200.0)
        self.assertEqual(profile["goal_water_l"], 2.5)
        self.assertEqual(profile["goal_sleep_h"], 8.0)
        self.assertEqual(profile["goal_steps"], 8000)
        self.assertIsNone(profile["height_cm"])
        self.assertEqual(profile["emergency_number"], "112")
        self.assertEqual(profile["distress_phrase"], "")
        self.assertEqual(profile["duress_code"], "")

    def test_save_location(self) -> None:
        db.save_location(-1.2921, 36.8219, 12.0)

        profile = db.get_profile()
        self.assertAlmostEqual(profile["last_lat"], -1.2921)
        self.assertAlmostEqual(profile["last_lon"], 36.8219)
        self.assertEqual(profile["last_location_accuracy"], 12.0)
        self.assertIsNotNone(profile["last_location_at"])

    def test_profile_round_trip(self) -> None:
        db.save_profile(
            {
                "name": "Ada",
                "sex": "Female",
                "age": 34,
                "height_cm": 170.0,
                "goal_weight_kg": 70.0,
                "goal_calories": 2000.0,
                "goal_water_l": 2.8,
                "goal_sleep_h": 7.5,
                "goal_steps": 10000,
            }
        )

        profile = db.get_profile()
        self.assertEqual(profile["name"], "Ada")
        self.assertEqual(profile["sex"], "Female")
        self.assertEqual(profile["age"], 34)
        self.assertEqual(profile["height_cm"], 170.0)
        self.assertEqual(profile["goal_weight_kg"], 70.0)
        self.assertEqual(profile["goal_calories"], 2000.0)
        self.assertEqual(profile["goal_water_l"], 2.8)
        self.assertEqual(profile["goal_sleep_h"], 7.5)
        self.assertEqual(profile["goal_steps"], 10000)

    def test_upsert_and_get_log(self) -> None:
        db.upsert_log(
            "2026-12-01",
            {
                "weight_kg": 72.4,
                "calories": 2100,
                "water_l": 2.5,
                "sleep_h": 7.5,
                "steps": 9000,
                "workout_min": 30,
                "resting_hr": 61,
                "notes": "Felt good.",
            },
        )

        log = db.get_log("2026-12-01")
        self.assertIsNotNone(log)
        assert log is not None
        self.assertEqual(log["weight_kg"], 72.4)
        self.assertEqual(log["calories"], 2100)
        self.assertEqual(log["steps"], 9000)
        self.assertEqual(log["notes"], "Felt good.")

    def test_upsert_updates_existing_day(self) -> None:
        db.upsert_log("2026-12-01", {"weight_kg": 72.4, "steps": 9000})
        db.upsert_log("2026-12-01", {"weight_kg": 72.1, "steps": 9500})

        log = db.get_log("2026-12-01")
        assert log is not None
        self.assertEqual(log["weight_kg"], 72.1)
        self.assertEqual(log["steps"], 9500)

    def test_list_logs_newest_first(self) -> None:
        db.upsert_log("2026-11-30", {"steps": 4000})
        db.upsert_log("2026-12-02", {"steps": 8000})
        db.upsert_log("2026-12-01", {"steps": 6000})

        days = [log["day"] for log in db.list_logs()]
        self.assertEqual(days, ["2026-12-02", "2026-12-01", "2026-11-30"])
        self.assertEqual([log["day"] for log in db.list_logs(limit=1)], ["2026-12-02"])

    def test_blank_day_is_deleted(self) -> None:
        db.upsert_log("2026-12-01", {"weight_kg": 72.4})
        db.upsert_log(
            "2026-12-01",
            {"weight_kg": 0, "calories": 0, "notes": "", "steps": 0},
        )
        self.assertIsNone(db.get_log("2026-12-01"))

    def test_delete_log(self) -> None:
        db.upsert_log("2026-12-01", {"steps": 8000})
        db.delete_log("2026-12-01")
        self.assertIsNone(db.get_log("2026-12-01"))
        self.assertEqual(db.list_logs(), [])


if __name__ == "__main__":
    unittest.main()
