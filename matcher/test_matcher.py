"""Offline regression checks for the packaged model and its decision policy."""

import json
import math
from pathlib import Path
import unittest

from matcher import compare
from matcher.baseline import is_likely_match
from matcher.features import canonical
from matcher.train import partition, summarize

ROOT = Path(__file__).parent


class MatcherTests(unittest.TestCase):
    def test_model_code_punctuation_and_case(self):
        for variant in ("WH 1000 XM5", "wh1000xm5", "WH-1000XM5"):
            with self.subTest(variant=variant):
                result = compare("Sony WH1000XM5", f"SONY {variant}")
                self.assertEqual(result["decision"], "match")
                self.assertEqual(result["reasons"], ["Shared model WH1000XM5"])

    def test_explicit_conflicts_cannot_auto_match(self):
        pairs = [
            ("Sony WH-1000XM5", "Sony WH1000XM4", "Different model codes"),
            ("Canon EOS R50 Body", "Canon EOS R50 Lens Kit", "Camera body vs lens kit"),
            (
                "AirPods Pro 2 USB-C",
                "AirPods Pro 2 Lightning",
                "Different connector types",
            ),
            ("Apple AirPods 4", "Apple AirPods 2", "Different model numbers"),
            (
                "A100 tablet 128GB",
                "A100 tablet 256 GB",
                "Different capacity or pack size",
            ),
            ("WH1000XM5 Black", "WH1000XM5 Silver", "Different colors"),
            (
                "Sony WH1000XM5",
                "Sony WH1000XM5 refurbished",
                "Different stated condition",
            ),
            (
                "Sony WH1000XM5 Headphones",
                "Sony WF1000XM5 Earbuds",
                "Different product types",
            ),
        ]
        for left, right, reason in pairs:
            with self.subTest(left=left, right=right):
                result = compare(left, right)
                self.assertEqual(result, compare(right, left))
                self.assertEqual(result["decision"], "reject")
                self.assertEqual(result["reasons"], [reason])
                self.assertEqual(result["score"], 0)

    def test_missing_titles_and_stop_words(self):
        for empty in ("", "\t\n", "!?...", "the and with"):
            with self.subTest(empty=empty):
                result = compare(empty, empty)
                self.assertEqual(result["decision"], "reject")
                self.assertEqual(result["score"], 0)

    def test_ambiguous_listing_goes_to_review(self):
        result = compare(
            "Sony WH-1000XM5 Wireless Headphones", "Sony Wireless Headphones"
        )
        self.assertEqual(result["decision"], "review")

    def test_accessory_requires_review_despite_high_score(self):
        product = "Apple AirPods Pro 2 USB-C"
        result = compare(product, product + " replacement case")
        self.assertGreater(result["score"], 0.74)
        self.assertEqual(result["decision"], "review")
        self.assertIn("accessory", result["reasons"][0])

    def test_unrelated_products_are_rejected(self):
        result = compare("Logitech MX Master mouse", "KitchenAid blender")
        self.assertEqual(result["decision"], "reject")

    def test_changes_a_false_positive_from_the_original_gate(self):
        left = "Sony WH-1000XM5 Wireless Headphones"
        right = "Sony WH-1000XM4 Wireless Headphones"
        self.assertTrue(is_likely_match(left, right))
        self.assertEqual(compare(left, right)["decision"], "reject")

    def test_feature_schema_and_scoring_are_symmetric(self):
        model = json.loads((ROOT / "weights.json").read_text(encoding="utf8"))
        left, right = "Bose QC45 black", "Bose QC45 wireless headphones black"
        result = compare(left, right)
        self.assertEqual(result, compare(right, left))
        features = result["features"]
        self.assertEqual(features.keys(), model["weights"].keys())
        self.assertTrue(all(0 <= value <= 1 for value in features.values()))
        z = model["intercept"] + sum(
            features[k] * w for k, w in model["weights"].items()
        )
        self.assertAlmostEqual(result["score"], 1 / (1 + math.exp(-z)), places=5)

    def test_eval_counts_and_thresholds_match_packaged_model(self):
        model = json.loads((ROOT / "weights.json").read_text(encoding="utf8"))
        metrics = json.loads((ROOT / "metrics.json").read_text(encoding="utf8"))
        self.assertEqual(metrics["thresholds"], model["thresholds"])
        for name in ("model", "baseline", "jaccard"):
            with self.subTest(method=name):
                result = metrics[name]
                self.assertEqual(
                    result["tp"] + result["fn"], metrics["test"]["positives"]
                )
                self.assertEqual(
                    result["tn"] + result["fp"], metrics["test"]["negatives"]
                )
                self.assertLessEqual(result["review_positives"], result["fn"])


class EvaluationTests(unittest.TestCase):
    def test_no_id_or_normalized_title_leaks_across_partitions(self):
        left = [(str(i), f"Brand A{i}") for i in range(50)]
        right = [(str(i), f"Brand B{i}") for i in range(50)]
        # Run a chain across repeated keys, both sources and spelling variants.
        left.extend([("0", "Brand B-37"), ("37", "brand b14")])
        groups = partition(left, right)
        self.assertEqual(groups, partition(left, right))
        seen_ids, seen_titles = set(), set()
        for a, b in groups.values():
            keys = {key for key, _ in a + b}
            titles = {canonical(t) for _, t in a + b}
            self.assertTrue(keys.isdisjoint(seen_ids))
            self.assertTrue(titles.isdisjoint(seen_titles))
            if "0" in keys:
                self.assertTrue({"14", "37"} <= keys)
            seen_ids.update(keys)
            seen_titles.update(titles)
        self.assertEqual(len(seen_ids), 50)
        self.assertEqual(sum(len(a) + len(b) for a, b in groups.values()), 102)

    def test_all_reviews_count_as_nonmatches(self):
        result = summarize([1, 0, 1, 0], ["review", "review", "match", "reject"])
        self.assertEqual(result["reviews"], 2)
        self.assertEqual(result["review_positives"], 1)
        self.assertEqual(result["recall"], 0.5)
        self.assertEqual(result["precision"], 1.0)


if __name__ == "__main__":
    unittest.main()
