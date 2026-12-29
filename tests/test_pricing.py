from decimal import Decimal
from itertools import product
from unittest import TestCase

from pricing import price_advice


def offers(*prices):
    return [
        dict(
            id=str(i),
            store=f"Store {i}",
            price=p,
            in_stock=True,
            decision="match",
            score=0.95,
        )
        for i, p in enumerate(prices)
    ]


class PricingTests(TestCase):
    def test_inventory_match_and_duplicate_filters_explain_every_row(self):
        rows = offers(100, 101, 102, 20, 30, 40, 90, 100, 9999)
        rows[3]["decision"] = "review"
        rows[4]["decision"] = "reject"
        rows[5]["in_stock"] = False
        rows[6].update(store="  STORE   0 ", score=0.8)
        rows[7].update(store="Store 1")
        result = price_advice(110, 50, 25, 20, rows)
        self.assertEqual(result["used_ids"], ["0", "7", "2"])
        self.assertEqual(set(result["exclusions"]), {"1", "3", "4", "5", "6", "8"})
        self.assertEqual(result["market_price"], 100)
        self.assertEqual(result["interval"], [100, 101])
        self.assertEqual(result, price_advice(110, 50, 25, 20, rows[::-1]))

    def test_outliers_do_not_manufacture_a_recommendation(self):
        for rows in [
            [],
            offers(10),
            offers(100, 100),
            offers(1, 100, 100),
            offers(99, 100, 1000),
        ]:
            with self.subTest(rows=rows):
                result = price_advice(100, 25, 30, 10, rows)
                self.assertEqual(result["action"], "review")
                self.assertEqual(result["reason"], "thin_market")
                self.assertIsNone(result["suggested_price"])
                self.assertIsNone(result["projected_margin"])

    def test_dispersion_blocks_suggestion(self):
        result = price_advice(100, 20, 30, 10, offers(30, 100, 180))
        self.assertEqual(result["reason"], "wide_spread")
        self.assertEqual(result["interval"], [65, 140])

    def test_median_and_hold_band(self):
        rows = offers(95, 99, 101.01, 110)
        result = price_advice(90, 50, 10, 20, rows)
        self.assertEqual(result["action"], "raise")
        self.assertEqual(result["suggested_price"], 100.01)
        self.assertEqual(result["projected_margin"], 50)
        self.assertEqual(price_advice(100, 50, 10, 20, rows)["action"], "hold")

    def test_floor_beats_hold_band_and_change_cap_can_force_review(self):
        rows = offers(100, 100, 100)
        result = price_advice(100, 80.01, 20, 10, rows)
        self.assertEqual(result["action"], "raise")
        self.assertEqual(result["suggested_price"], 100.02)
        self.assertEqual(result["reason"], "margin_floor")
        conflict = price_advice(100, 80.01, 20, 0, rows)
        self.assertEqual(conflict["reason"], "infeasible")
        self.assertIsNone(conflict["suggested_price"])

    def test_inward_rounding_preserves_change_limit(self):
        for quote, expected in [(14, 12.58), (10, 12.1)]:
            result = price_advice(12.34, 3, 20, 2, offers(quote, quote, quote))
            self.assertEqual(result["change_bounds"], [12.1, 12.58])
            self.assertEqual(result["suggested_price"], expected)

    def test_malformed_inputs(self):
        rows = offers(1, 2, 3)
        for values in [
            (0, 1, 20, 5),
            (1, -1, 20, 5),
            (10, 2, 100, 2),
            (1, 1, 0, 101),
            (1, float("inf"), 0, 10),
            (float("nan"), 1, 2, 3),
        ]:
            with self.assertRaises(ValueError):
                price_advice(*values, rows)
        with self.assertRaises(ValueError):
            price_advice(1, 0, 0, 10, rows + rows)
        rows[0]["price"] = float("nan")
        rows[1]["score"] = float("inf")
        rows[2]["store"] = " "
        result = price_advice(10, 3, 10, 20, rows)
        self.assertIsNone(result["market_price"])
        self.assertEqual(len(result["exclusions"]), 3)

    def test_every_action_obeys_both_limits(self):
        for price, cost, margin, cap, quote in product(
            [0.01, 5, 10.75, 100],
            [0, 0.51, 50],
            [0, 23, 99],
            [0, 0.75, 10, 100],
            [1, 10, 110],
        ):
            result = price_advice(price, cost, margin, cap, offers(quote, quote, quote))
            if result["action"] == "review":
                self.assertGreater(result["floor"], result["change_bounds"][1])
                continue
            suggested = Decimal(str(result["suggested_price"]))
            previous = Decimal(str(price))
            self.assertGreater(suggested, 0)
            self.assertGreaterEqual(
                suggested * (100 - margin), Decimal(str(cost)) * 100
            )
            self.assertLessEqual(
                abs(previous - suggested) * 100, previous * Decimal(str(cap))
            )
