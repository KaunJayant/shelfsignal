import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

import monitor
from app import app
from live_fetch import _extract, _target, _resolve
from matcher.transformer import compare_transformer


def fixture(url, price=320, stock=True):
    return dict(
        url=url, title="Sony WH-1000XM5", price=price, currency="USD", in_stock=stock
    )


class FetchTests(TestCase):
    def test_public_https_only(self):
        for url in [
            "https://localhost/path",
            "http://a.example",
            "https://user@shop.example",
            "https://127.0.0.1",
            "https://store.example:444",
        ]:
            with self.assertRaises(ValueError):
                _target(url)
        with patch(
            "socket.getaddrinfo", return_value=[(0, 0, 0, "", ("10.0.0.1", 443))]
        ):
            with self.assertRaises(ValueError):
                _resolve("shop.example")

    def test_structured_offer(self):
        html = """<script type="application/ld+json">{"@graph":[{"@type":"Product","name":"Case","offers":{"priceCurrency":"INR","price":"799.75","availability":"https://schema.org/OutOfStock"}}]}</script>"""
        product = _extract(html, "https://shop.example")
        self.assertEqual(product["price"], 799.75)
        self.assertFalse(product["in_stock"])
        with self.assertRaises(ValueError):
            _extract(html + html, "https://shop.example")
        with self.assertRaises(ValueError):
            _extract(html.replace("799.75", "NaN"), "https://shop.example")

    def test_meta_only_unknown_availability(self):
        p = _extract(
            '<meta property="og:title" content="Desk"><meta property="product:price:amount" content="95"><meta property="product:price:currency" content="USD">',
            "https://desk.example",
        )
        self.assertIsNone(p["in_stock"])


class DeskTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(monitor, "DB", Path(tmp.name) / "test.db"))
        self.clock = self.enterContext(
            patch.object(monitor, "now", return_value=1700000000)
        )
        self.fetch = self.enterContext(
            patch.object(monitor, "fetch_product", side_effect=fixture)
        )
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def add(self, store="my"):
        result = self.client.post(
            "/api/watch", json=dict(url=f"https://{store}.example/item", hours=1)
        )
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()["id"]

    def test_scheduler_persistence_changes_and_delete(self):
        wid = self.add()
        self.fetch.side_effect = lambda url: fixture(url, 290, False)
        monitor.tick()
        self.assertEqual(self.fetch.call_count, 1)
        self.clock.return_value += 3600
        monitor.tick()
        item = self.client.get("/api/watch").json()[0]
        self.assertEqual(item["changes"][0]["after"], 290)
        self.assertEqual(len(item["history"]), 2)
        self.client.post(f"/api/watch/{wid}/pause")
        self.clock.return_value += 3600
        monitor.tick()
        self.assertEqual(self.fetch.call_count, 2)
        self.client.post(f"/api/watch/{wid}/resume")
        self.fetch.side_effect = ValueError("failed")
        monitor.tick()
        self.assertEqual(self.client.get("/api/watch").json()[0]["error"], "failed")
        self.client.post(f"/api/watch/{wid}/remove")
        self.assertFalse(self.client.get("/api/watch").json())
        with monitor.database() as db:
            self.assertEqual(monitor.read(db, wid), [])

    def test_identity_change_does_not_mix_series(self):
        self.add()
        self.fetch.side_effect = lambda url: dict(fixture(url), currency="EUR")
        self.clock.return_value += 3600
        monitor.tick()
        watch = self.client.get("/api/watch").json()[0]
        self.assertEqual(len(watch["history"]), 1)
        self.assertIn("currency changed", watch["error"])

    def test_monitor_to_pricing(self):
        own = self.add()
        for store in ("first", "second", "third"):
            self.add(store)
        payload = self.client.post(
            "/api/basket", json=dict(merchant=own, cost=175)
        ).json()
        product = self.client.post("/api/analyze", json=payload).json()["products"][0]
        self.assertEqual(payload["model"], "weblink")
        self.assertEqual(product["advice"]["action"], "review")
        self.assertEqual(product["advice"]["used_ids"], [])
        payload["overrides"] = {o["id"]: "match" for o in product["offers"]}
        product = self.client.post("/api/analyze", json=payload).json()["products"][0]
        self.assertEqual(product["advice"]["action"], "hold")

    def test_cross_origin_write_rejected(self):
        self.assertEqual(
            self.client.post(
                "/api/watch",
                headers={"Origin": "https://site.example"},
                json={"url": "https://shop.example"},
            ).status_code,
            403,
        )
        self.fetch.assert_not_called()

    def test_model_selection_and_review_gate(self):
        for web in (True, False):
            a, b = "Sony WH1000XM5", "Sony WH-1000XM5"
            self.assertEqual(
                compare_transformer(a, b, web), compare_transformer(b, a, web)
            )
            self.assertEqual(compare_transformer(a, "Sony WH1000XM4", web)["score"], 0)
        products = self.client.post("/api/analyze", json={"model": "web"}).json()[
            "products"
        ]
        self.assertTrue(
            any(o["original"] == "match" for p in products for o in p["offers"])
        )
        self.assertTrue(all(not p["advice"]["used_ids"] for p in products))
        self.assertIn(
            "transformer",
            self.client.post("/api/export", json={"model": "transformer"}).text,
        )
