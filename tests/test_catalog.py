import csv
from io import StringIO
from pathlib import Path
import unittest

from catalog import COLUMNS, MAX_OFFERS, parse_catalog, safe_csv_cell


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "catalog.csv"
ROW = dict(
    sku="X1",
    title="Mirrorless Camera, Black",
    price="110.00",
    cost="70",
    currency="USD",
    store="A",
    offer_title="Black mirrorless camera",
    offer_price="100",
    in_stock="true",
)


def make_csv(*changes):
    out = StringIO()
    writer = csv.DictWriter(out, fieldnames=COLUMNS)
    writer.writeheader()
    for change in changes:
        writer.writerow({**ROW, **change})
    return out.getvalue()


class CatalogTests(unittest.TestCase):
    def test_demo_grouping_and_ids(self):
        products = parse_catalog(EXAMPLE.read_text(encoding="utf-8"))
        self.assertEqual(
            [p["id"] for p in products], ["SONY-XM5", "AIRPODS-PRO-2", "CANON-R50"]
        )
        self.assertEqual(products[0]["price"], 349.99)
        offers = [offer for product in products for offer in product["offers"]]
        self.assertGreaterEqual(min(len(p["offers"]) for p in products), 6)
        self.assertTrue(any(not offer["in_stock"] for offer in offers))
        ids = [item["id"] for item in products + offers]
        self.assertEqual(len(ids), len(set(ids)))

    def test_preserve_order_and_accept_utf8_bom_quotes_and_whitespace(self):
        text = make_csv(
            {"currency": "usd"}, {"sku": "Y1"}, {"store": "B", "in_stock": " No "}
        )
        first, second = parse_catalog("\ufeff" + text)
        self.assertEqual(first["currency"], "USD")
        self.assertEqual(first["title"], "Mirrorless Camera, Black")
        self.assertEqual([o["store"] for o in first["offers"]], ["A", "B"])
        self.assertFalse(first["offers"][1]["in_stock"])
        self.assertEqual(second["id"], "Y1")

    def test_offer_identity_survives_repricing_and_reordering(self):
        before = parse_catalog(make_csv({}, {"store": "B"}))[0]["offers"]
        after = parse_catalog(
            make_csv({"store": "B"}, {"in_stock": "0", "offer_price": "90"})
        )[0]["offers"]
        self.assertEqual(before[0]["id"], after[1]["id"])
        self.assertEqual(before[1]["id"], after[0]["id"])

    def test_reject_invalid_cells_with_line_number(self):
        for field, value in [
            ("sku", "../bad"),
            ("title", " "),
            ("price", "NaN"),
            ("price", "0"),
            ("cost", "-1"),
            ("cost", "Infinity"),
            ("offer_price", "1.155"),
            ("offer_price", "1e6"),
            ("price", "1000000001"),
            ("store", "x" * 81),
            ("offer_title", "\x00"),
            ("in_stock", "sometimes"),
            ("currency", "XYZ"),
        ]:
            with self.subTest(field=field, value=value):
                with self.assertRaisesRegex(ValueError, "Line 2:"):
                    parse_catalog(make_csv({field: value}))

    def test_reject_inconsistent_and_duplicate_rows(self):
        for change in [
            {"store": "B", "title": "Different"},
            {"cost": "21"},
            {"price": "1"},
            {"sku": "A2", "currency": "EUR"},
            {"store": "a", "offer_price": "32"},
        ]:
            with self.subTest(change=change):
                with self.assertRaisesRegex(ValueError, "Line 3:"):
                    parse_catalog(make_csv({}, change))

    def test_reject_incomplete_or_malformed_files(self):
        for text in [
            "",
            "\ufeff",
            make_csv(),
            "sku,cost,cost",
            make_csv() + "X,Y\n",
            make_csv() + 'x,"unterminated',
        ]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    parse_catalog(text)

    def test_offer_limit(self):
        rows = [{"store": str(i)} for i in range(MAX_OFFERS)]
        self.assertEqual(len(parse_catalog(make_csv(*rows))[0]["offers"]), MAX_OFFERS)
        with self.assertRaisesRegex(ValueError, str(MAX_OFFERS)):
            parse_catalog(make_csv(*rows, {"store": "extra"}))

    def test_spreadsheet_safe_cells(self):
        for cell in ["=SUM(A1)", "+A1", "-A1", " @A1", "\t=1", "\r@A1", "\ufeff＝1"]:
            self.assertEqual(safe_csv_cell(cell), "'" + cell)
        for value in ["Camera, blue", 0, -2.5, False, None]:
            self.assertEqual(safe_csv_cell(value), value)
