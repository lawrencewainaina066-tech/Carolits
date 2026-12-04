"""Tests for watch imports and sample syncs."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import db  # noqa: E402
import fitbit  # noqa: E402
import watch_sync  # noqa: E402


class WatchImportTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.db_file = Path(self.tempdir.name) / "carolits-watch.db"
        self.env = patch.dict(
            os.environ,
            {
                "CAROLITS_DB": str(self.db_file),
                "CAROLITS_FITBIT_CLIENT_ID": "test-client",
                "CAROLITS_FITBIT_CLIENT_SECRET": "test-secret",
            },
        )
        self.env.start()
        db.init_db()

    def tearDown(self) -> None:
        self.env.stop()
        self.tempdir.cleanup()

    def test_csv_import_accepts_aliases_and_pounds(self) -> None:
        data = (
            "date,steps,sleep_hours,resting_heart_rate,weight_lbs\n"
            "2026-12-01,8200,7.5,61,160\n"
            "2026-12-02,9100,6.75,59,159.5\n"
        ).encode("utf-8")

        result = watch_sync.import_csv(data)

        self.assertTrue(result.ok)
        self.assertEqual(result.days_updated, 2)
        first = db.get_log("2026-12-01")
        assert first is not None
        self.assertEqual(first["steps"], 8200)
        self.assertEqual(first["sleep_h"], 7.5)
        self.assertEqual(first["resting_hr"], 61)
        self.assertAlmostEqual(first["weight_kg"], 72.57, places=2)

    def test_watch_import_does_not_overwrite_manual_values(self) -> None:
        db.upsert_log("2026-12-01", {"weight_kg": 80.0})
        data = b"date,weight_kg,steps\n2026-12-01,70.0,5000\n"

        result = watch_sync.import_csv(data)

        self.assertTrue(result.ok)
        log = db.get_log("2026-12-01")
        assert log is not None
        self.assertEqual(log["weight_kg"], 80.0)
        self.assertEqual(log["steps"], 5000)

    def test_json_import(self) -> None:
        payload = json.dumps(
            [
                {"day": "2026-12-01", "steps": 4000, "sleep_minutes": 420},
                {"day": "2026-12-02", "steps": 5000, "workout_min": 30},
            ]
        ).encode("utf-8")

        result = watch_sync.import_json(payload)

        self.assertTrue(result.ok)
        self.assertEqual(result.days_updated, 2)
        log = db.get_log("2026-12-01")
        assert log is not None
        self.assertEqual(log["sleep_h"], 7.0)

    def test_apple_health_xml_import(self) -> None:
        xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<HealthData>
  <Record type="HKQuantityTypeIdentifierStepCount" startDate="2026-12-01 09:00:00 +0000" endDate="2026-12-01 10:00:00 +0000" value="1200" unit="count"/>
  <Record type="HKQuantityTypeIdentifierStepCount" startDate="2026-12-01 11:00:00 +0000" endDate="2026-12-01 12:00:00 +0000" value="800" unit="count"/>
  <Record type="HKQuantityTypeIdentifierRestingHeartRate" startDate="2026-12-01 08:00:00 +0000" endDate="2026-12-01 08:00:00 +0000" value="62" unit="count/min"/>
  <Record type="HKCategoryTypeIdentifierSleepAnalysis" startDate="2026-12-01 22:00:00 +0000" endDate="2026-12-02 05:00:00 +0000" value="HKCategoryValueSleepAnalysisAsleep"/>
  <Workout startDate="2026-12-01 17:00:00 +0000" endDate="2026-12-01 17:30:00 +0000"/>
</HealthData>
"""
        result = watch_sync.import_file(xml, "export.xml")

        self.assertTrue(result.ok)
        self.assertEqual(result.days_updated, 2)
        log = db.get_log("2026-12-01")
        assert log is not None
        self.assertEqual(log["steps"], 2000)
        self.assertEqual(log["resting_hr"], 62)
        self.assertEqual(log["workout_min"], 30)
        sleep = db.get_log("2026-12-02")
        assert sleep is not None
        self.assertAlmostEqual(sleep["sleep_h"], 7.0, places=2)

    def test_apple_health_zip_import(self) -> None:
        xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<HealthData>
  <Record type="HKQuantityTypeIdentifierStepCount" startDate="2026-12-01 09:00:00 +0000" endDate="2026-12-01 10:00:00 +0000" value="1500" unit="count"/>
</HealthData>
"""
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("apple_health_export/export.xml", xml)

        result = watch_sync.import_file(buffer.getvalue(), "export.zip")

        self.assertTrue(result.ok)
        log = db.get_log("2026-12-01")
        assert log is not None
        self.assertEqual(log["steps"], 1500)

    def test_demo_sync_is_stable_for_a_day(self) -> None:
        day = date(2026, 12, 2)
        first = watch_sync.sync_demo(3, today=day)
        first_log = db.get_log(day.isoformat())
        second = watch_sync.sync_demo(3, today=day)
        second_log = db.get_log(day.isoformat())

        self.assertEqual(first.rows_seen, 3)
        self.assertEqual(second.rows_seen, 3)
        self.assertEqual(first_log["steps"], second_log["steps"])
        self.assertIsNotNone(db.get_device("demo"))

    def test_fitbit_state_is_signed_and_short_lived(self) -> None:
        state = fitbit.new_state()

        self.assertTrue(fitbit.verify_state(state))
        self.assertTrue(fitbit.verify_state(state, max_age_seconds=60))
        tampered = state[:-1] + ("0" if state[-1] != "0" else "1")
        self.assertFalse(fitbit.verify_state(tampered))
        self.assertFalse(fitbit.verify_state(state, max_age_seconds=-1))
        self.assertFalse(fitbit.verify_state(None))

        url = fitbit.authorize_url(state)
        self.assertIn("fitbit.com/oauth2/authorize", url)
        self.assertIn("state=", url)


if __name__ == "__main__":
    unittest.main()
