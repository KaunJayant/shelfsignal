from statistics import fmean
from unittest import TestCase

from forecast import forecast


def series(prices):
    return [
        {"timestamp": 1_700_000_000 + day * 86_400, "price": p}
        for day, p in enumerate(prices)
    ]


class ForecastTests(TestCase):
    def test_abstains_on_short_or_repeated_history(self):
        for rows in ([], series([100] * 9), series([90, 120]) * 12):
            result = forecast(rows)
            self.assertEqual(result["status"], "insufficient")
            self.assertIsNone(result["next_price"])
            self.assertIsNone(result["mae"])
            self.assertIsNone(result["baseline_mae"])

    def test_flat_history_uses_persistence(self):
        result = forecast(series([99.99] * 10))
        self.assertEqual(result["evaluation_count"], 3)
        self.assertEqual(result["next_price"], 99.99)
        self.assertEqual(result["method"], "persistence")
        self.assertEqual(result["mae"], 0)
        self.assertEqual(result["baseline_mae"], 0)

    def test_irregular_trend_does_not_know_future_observation_times(self):
        rows = [
            r for day, r in enumerate(series(range(100, 120))) if day not in (5, 13)
        ]
        result = forecast(rows)
        self.assertEqual(result["count"], 18)
        self.assertEqual(result["next_price"], 120)
        self.assertEqual(result["horizon_seconds"], 86400)
        self.assertEqual(result["method"], "trend")
        # The second skipped day costs one unit of error on one of 11 scored rows.
        self.assertEqual(result["mae"], 0.0909)
        self.assertEqual(result["baseline_mae"], 1.0909)

    def test_frozen_origins_reproduce_the_last_fourteen_errors(self):
        prices = list(range(100, 112)) + list(range(111, 99, -1))
        rows = series(prices)
        # Start the independent replay at the 10-row minimum. Reconstruct
        # cumulative error by subtracting the earlier three scored predictions.
        prefix = forecast(rows[:10])
        errors = [
            abs(forecast(rows[:end])["next_price"] - prices[end])
            for end in range(10, len(rows))
        ]
        result = forecast(rows)
        count = result["evaluation_count"]
        expected = (prefix["mae"] * prefix["evaluation_count"] + sum(errors)) / count
        self.assertAlmostEqual(result["mae"], expected, places=4)
        baseline = fmean(
            abs(prices[end] - prices[end - 1]) for end in range(7, len(rows))
        )
        self.assertAlmostEqual(result["baseline_mae"], baseline, places=4)
        self.assertGreater(result["mae"], result["baseline_mae"])

    def test_repeated_timestamps_are_collapsed_before_evaluation(self):
        rows = series([90] * 10)
        duplicates = [dict(row, price=110) for row in rows]
        self.assertEqual(
            forecast(duplicates + rows[::-1]), forecast(series([100] * 10))
        )

    def test_invalid_data(self):
        for row in [
            {"timestamp": 0, "price": float("nan")},
            {"timestamp": 0, "price": float("inf")},
            {"timestamp": 10, "price": 0},
            {"timestamp": 1.3, "price": 12.50},
            {"timestamp": True, "price": 100},
            {"price": 1},
        ]:
            with self.assertRaises(ValueError):
                forecast([row])
