"""Exercise the same endpoints used by the pricing desk."""

import csv
import io
import unittest

from fastapi.testclient import TestClient
from app import app


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def analyze(self, **options):
        response = self.client.post("/api/analyze", json=options)
        self.assertEqual(response.status_code, 200, response.text[:100])
        return response.json()["products"]

    def test_sample_round_trip(self):
        self.assertIn("ShelfSignal", self.client.get("/").text)
        products = self.analyze()
        self.assertEqual(
            [p["advice"]["action"] for p in products], ["lower", "hold", "raise"]
        )
        self.assertEqual(products[0]["advice"]["suggested_price"], 317)
        self.assertEqual(
            products, self.analyze(catalog=self.client.get("/example.csv").text)
        )

    def test_review_does_not_leak_to_next_request(self):
        product = self.analyze()[0]
        removed = product["advice"]["used_ids"][:3]
        revised = self.analyze(overrides=dict.fromkeys(removed, "reject"))[0]
        self.assertEqual(revised["advice"]["action"], "review")
        self.assertIsNone(revised["advice"]["suggested_price"])
        self.assertEqual(product, self.analyze()[0])

    def test_audit_export_preserves_original_decision(self):
        offer = self.analyze()[0]["offers"][0]
        response = self.client.post(
            "/api/export", json={"overrides": {offer["id"]: "reject"}}
        )
        self.assertEqual(response.status_code, 200)
        rows = list(csv.DictReader(io.StringIO(response.text)))
        self.assertEqual(len(rows), 22)
        row = rows[0]
        self.assertEqual(
            (row["model_decision"], row["final_decision"]), ("match", "reject")
        )
        self.assertEqual((row["manual_review"], row["used"]), ("True", "False"))

    def test_invalid_imports_and_settings(self):
        for options in [
            {"overrides": {"missing": "match"}},
            {"margin": 101},
            {"max_change": -5},
            {"catalog": "nothing"},
            {"other": 1},
        ]:
            for endpoint in ("analyze", "export"):
                with self.subTest(options=options, endpoint=endpoint):
                    self.assertEqual(
                        self.client.post("/api/" + endpoint, json=options).status_code,
                        422,
                    )

    def test_evaluation(self):
        data = self.client.get("/api/benchmark").json()
        curve = data["validation_curve"]
        self.assertEqual([p["cutoff"] for p in curve], list(range(5, 100)))
        for prev, current in zip(curve, curve[1:]):
            for key in ("tp", "fp"):
                self.assertGreaterEqual(prev[key], current[key])
        selected = next(
            p for p in curve if p["cutoff"] == round(100 * data["thresholds"]["match"])
        )
        for key in ("tp", "fp"):
            self.assertEqual(selected[key], data["validation_scores"]["model"][key])
        for name in ["model", "baseline", "jaccard"]:
            method = data[name]
            self.assertEqual(
                data["test"]["pairs"], sum(method[k] for k in ("tp", "fp", "fn", "tn"))
            )
            self.assertAlmostEqual(
                method["precision"],
                method["tp"] / (method["tp"] + method["fp"]),
                places=5,
            )
