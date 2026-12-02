"""Tests for the pure metric helpers."""

from __future__ import annotations

import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import metrics  # noqa: E402


class BmiTest(unittest.TestCase):
    def test_bmi_calculation(self) -> None:
        value = metrics.bmi(70, 175)
        assert value is not None
        self.assertAlmostEqual(value, 22.857, places=3)

    def test_bmi_missing_values(self) -> None:
        self.assertIsNone(metrics.bmi(None, 175))
        self.assertIsNone(metrics.bmi(70, None))
        self.assertIsNone(metrics.bmi(70, 0))

    def test_bmi_categories(self) -> None:
        self.assertEqual(metrics.bmi_category(None), "Not enough data")
        self.assertEqual(metrics.bmi_category(18.4), "Underweight")
        self.assertEqual(metrics.bmi_category(18.5), "Healthy range")
        self.assertEqual(metrics.bmi_category(24.9), "Healthy range")
        self.assertEqual(metrics.bmi_category(25.0), "Overweight")
        self.assertEqual(metrics.bmi_category(29.9), "Overweight")
        self.assertEqual(metrics.bmi_category(30.0), "Obese")


class StreakTest(unittest.TestCase):
    def setUp(self) -> None:
        self.today = date(2026, 12, 2)

    def test_counts_through_today(self) -> None:
        days = ["2026-11-30", "2026-12-01", "2026-12-02"]
        self.assertEqual(metrics.streak(days, self.today), 3)

    def test_today_not_logged_yet(self) -> None:
        days = ["2026-11-30", "2026-12-01"]
        self.assertEqual(metrics.streak(days, self.today), 2)

    def test_gap_breaks_streak(self) -> None:
        days = ["2026-11-29", "2026-12-01", "2026-12-02"]
        self.assertEqual(metrics.streak(days, self.today), 2)

    def test_no_entries(self) -> None:
        self.assertEqual(metrics.streak([], self.today), 0)
        self.assertEqual(metrics.streak(["2026-11-20"], self.today), 0)


class AverageTest(unittest.TestCase):
    def test_ignores_missing_values(self) -> None:
        self.assertEqual(metrics.average([1, 2, None, 3]), 2.0)

    def test_empty(self) -> None:
        self.assertIsNone(metrics.average([]))
        self.assertIsNone(metrics.average([None, None]))


if __name__ == "__main__":
    unittest.main()
