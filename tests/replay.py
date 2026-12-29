"""Optional API replay using the same pinned data and splits as training."""

import argparse
import csv
import io
from pathlib import Path
from unittest import TestCase

from fastapi.testclient import TestClient

from app import app
from matcher.train import partition, read_catalog, summarize


def encode(header, rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(header.split(","))
    writer.writerows(rows)
    return stream.getvalue()


def main(cache):
    cache.mkdir(exist_ok=True, parents=True)
    left, right = partition(read_catalog(cache, "Abt"), read_catalog(cache, "Buy"))[
        "test"
    ]
    # Dummy amounts isolate title linkage. IDs are replaced with positional SKUs.
    listings = encode(
        "store,offer_title,offer_price,in_stock,currency",
        (("Buy", title, 100, "yes", "USD") for _, title in right),
    )
    labels, decisions = [], []
    check = TestCase()
    with TestClient(app) as client:
        for start in range(0, len(left), 50):
            chunk = left[start : start + 50]
            products = encode(
                "sku,title,price,cost,currency",
                ((i, title, 100, 50, "USD") for i, (_, title) in enumerate(chunk)),
            )
            payload = {"sources": {"products": products, "listings": listings}}
            response = client.post("/api/analyze", json=payload)
            response.raise_for_status()
            result = response.json()["products"]
            exported = client.post("/api/export", json=payload)
            exported.raise_for_status()
            rows = csv.DictReader(io.StringIO(exported.text))
            for (key, _), product in zip(chunk, result, strict=True):
                # One source store can never clear the three-store minimum.
                check.assertEqual(product["advice"]["action"], "review")
                for offer in product["offers"]:
                    labels.append(int(key == right[offer["source_index"]][0]))
                    decisions.append(offer["original"])
                    row = next(rows)
                    check.assertEqual(row["model_decision"], offer["original"])
                    check.assertEqual(row["final_decision"], offer["decision"])
                    check.assertEqual(row["offer_title"], offer["title"])
            check.assertIsNone(next(rows, None))
        metrics = client.get("/api/benchmark").json()
    check.assertEqual(len(labels), metrics["test"]["pairs"])
    check.assertEqual(summarize(labels, decisions), metrics["model"])
    print(
        f"Verified {len(labels):,} pair scores and CSV decisions for {len(left)} held-out queries."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path(".local/abt-buy"))
    main(parser.parse_args().data)
