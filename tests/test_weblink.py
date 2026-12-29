"""Regression checks for the web scorer and the independent review policy."""

import unittest

from app import Analysis, analyze, benchmark, compare_pair, Pair
from matcher.weblink import compare_web, features, weights


class WebTests(unittest.TestCase):
    def test_order_independence(self):
        for a, b in [
            (
                "Sony WH-1000XM5 Wireless Headphones",
                "Sony WH1000XM5 Bluetooth Headphones",
            ),
            ("Samsung 980 PRO 1TB SSD", "Samsung SSD 980 Pro 1 TB"),
        ]:
            self.assertEqual(features(a, b), features(b, a))
            self.assertEqual(compare_web(a, b), compare_web(b, a))
            self.assertEqual(
                compare_pair(Pair(left=a, right=b))["weblink"]["decision"], "match"
            )

    def test_variants_and_missing(self):
        for a, b in [
            ("Samsung 980 PRO 1TB SSD", "Samsung 980 PRO 2TB SSD"),
            ("Sony WH-1000XM5", "Sony WH-1000XM4"),
            (
                "Epson A4 Premium Glossy Photo Paper",
                "Epson A3 Premium Glossy Photo Paper",
            ),
            ("---", "---"),
            ("", None),
        ]:
            self.assertEqual(compare_web(a, b)["decision"], "reject")

    def test_review_before_pricing(self):
        first = analyze(Analysis(model="weblink"))["products"][0]
        self.assertFalse(first["advice"]["used_ids"])
        candidates = [
            o for o in first["offers"] if o["original"] == "match" and o["in_stock"]
        ]
        self.assertGreaterEqual(len(candidates), 3)
        self.assertTrue(all(o["decision"] == "review" for o in candidates))
        approved = {o["id"]: "match" for o in candidates[:3]}
        after = analyze(Analysis(model="weblink", overrides=approved))["products"][0]
        self.assertEqual(set(after["advice"]["used_ids"]), set(approved))

    def test_metrics_consistency(self):
        report = benchmark()
        self.assertEqual(report["weblink"]["threshold"], weights()["cutoff"])
        self.assertGreaterEqual(
            report["weblink"]["validation_scores"]["precision"], 0.61
        )
        self.assertEqual(
            report["weblink"]["model"], report["web_audit"]["gold"]["weblink"]
        )
        for sample in report["web_audit"].values():
            for model in ("weblink", "transformer"):
                stats = sample[model]
                self.assertEqual(stats["tp"] + stats["fn"], sample["positives"])
                self.assertEqual(
                    stats["tn"] + stats["fp"] + sample["positives"], sample["pairs"]
                )
                self.assertAlmostEqual(
                    stats["tp"] / (stats["tp"] + stats["fp"]),
                    stats["precision"],
                    places=6,
                )
                self.assertAlmostEqual(
                    stats["tp"] / sample["positives"], stats["recall"], places=6
                )
            for metric in ("precision", "recall", "f1"):
                self.assertGreater(
                    sample["weblink"][metric], sample["transformer"][metric]
                )
