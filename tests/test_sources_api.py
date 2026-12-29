import csv
import io
import unittest

from fastapi.testclient import TestClient

from app import app


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.sources = {
            name: self.client.get(f"/examples/{name}.csv").text
            for name in ("products", "listings")
        }

    def test_independent_catalogs(self):
        response = self.client.post("/api/analyze", json={"sources": self.sources})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["discovery"])
        products = response.json()["products"]
        self.assertEqual(len(products), 3)
        for p in products:
            self.assertEqual(
                [o["retrieval_rank"] for o in p["offers"]], list(range(1, 11))
            )
        sony = next(p for p in products if p["id"] == "SONY-XM5")
        self.assertEqual(sony["advice"]["suggested_price"], 317)
        review = next(o for o in sony["offers"] if o["decision"] == "review")
        self.assertNotIn(review["id"], sony["advice"]["used_ids"])
        response = self.client.post(
            "/api/export",
            json={"sources": self.sources, "overrides": {review["id"]: "match"}},
        )
        rows = list(csv.DictReader(io.StringIO(response.text)))
        self.assertEqual(len(rows), 30)
        manual = next(r for r in rows if r["manual_review"] == "True")
        self.assertEqual(manual["used"], "True")
        self.assertEqual(manual["retrieval_rank"], str(review["retrieval_rank"]))

    def test_cross_sku_ambiguity(self):
        sources = {
            "products": "sku,title,price,cost,currency\nA,Sony WH1000XM5,350,210,USD\nB,Sony WH1000XM5,355,215,USD",
            "listings": "store,offer_title,offer_price,in_stock,currency\nHiFi,Sony WH1000XM5,320,yes,USD",
        }

        def run(overrides):
            return self.client.post(
                "/api/analyze", json={"sources": sources, "overrides": overrides}
            )

        def offers(response):
            return [p["offers"][0] for p in response.json()["products"]]

        a, b = offers(run({}))
        for listing in (a, b):
            self.assertEqual(listing["original"], "match")
            self.assertEqual(listing["decision"], "review")
        confirmed = {a["id"]: "match"}
        self.assertEqual(
            [o["decision"] for o in offers(run(confirmed))], ["match", "review"]
        )
        self.assertEqual(run({**confirmed, b["id"]: "match"}).status_code, 422)
        self.assertEqual(
            [o["decision"] for o in offers(run({b["id"]: "reject"}))],
            ["match", "reject"],
        )

    def test_mixed_mode_invalid(self):
        self.assertEqual(
            self.client.post(
                "/api/analyze", json={"sources": self.sources, "catalog": "bad"}
            ).status_code,
            422,
        )
