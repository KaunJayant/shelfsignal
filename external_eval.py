"""Frozen model transfer and chronological price evaluation. No fitting on WDC."""

import csv
import gzip
import json
import sys
import zipfile
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from statistics import median
from urllib.request import urlopen

from forecast import forecast
from matcher import compare
from matcher.train import summarize
from matcher.transformer import compare_transformer

SOURCES = {
    "val_pair.zip": (
        "https://data.dws.informatik.uni-mannheim.de/largescaleproductcorpus/data/wdc-products/val_pair.zip",
        "15bb323e9aff4771be1baaeb048c9b6ef7459446ccbadca61cc9cb1272cb4143",
    ),
    "wdc.zip": (
        "https://data.dws.informatik.uni-mannheim.de/largescaleproductcorpus/data/wdc-products/80pair.zip",
        "b2044939cee5ea6f12148a2f3551508de3cb77660dfc91767c44daaf9d8a9c4a",
    ),
    "OJ.csv": (
        "https://vincentarelbundock.github.io/Rdatasets/csv/ISLR/OJ.csv",
        "f3229b1c5574f339bdbc95e517efcf8b5422c843597eb05649057afc095559c2",
    ),
}


def load(folder, name):
    path = folder / name
    url, digest = SOURCES[name]
    if not path.exists():
        with urlopen(url, timeout=90) as resp:
            path.write_bytes(resp.read())
    if sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError(f"Unexpected {name} checksum")
    return path


def transfer(path):
    with zipfile.ZipFile(path) as archive:
        raw = gzip.decompress(archive.read("wdcproducts80cc20rnd100un_gs.json.gz"))
    rows = [json.loads(r) for r in raw.splitlines()]
    labels = [int(row["label"]) for row in rows]
    result = {"pairs": len(rows), "positives": sum(labels)}
    predictions = []
    for name, model in [("logistic", compare), ("transformer", compare_transformer)]:
        decisions = [
            model(r["title_left"] or "", r["title_right"] or "")["decision"]
            for r in rows
        ]
        result[name] = summarize(labels, decisions)
        predictions.append(decisions)
    consensus = [a if a == b else "review" for a, b in zip(*predictions)]
    result["consensus"] = summarize(labels, consensus)
    return result


def temporal(path):
    series = defaultdict(lambda: defaultdict(list))
    with path.open(encoding="utf8", newline="") as stream:
        for row in csv.DictReader(stream):
            for brand in ["CH", "MM"]:
                series[row["StoreID"] + "-" + brand][int(row["WeekofPurchase"])].append(
                    float(row["SalePrice" + brand])
                )
    totals = [0, 0]
    count = 0
    scores = {}
    for key, weekly in sorted(series.items()):
        history = [
            {"timestamp": week * 604800, "price": median(prices)}
            for week, prices in sorted(weekly.items())
        ]
        metrics = forecast(history)
        scores[key] = metrics
        # Publish errors, not the source records. Refit at each observed origin.
        metrics["replay"] = []
        for i in range(10, len(history)):
            past = history[:i]
            y = history[i]["price"]
            predicted = forecast(past)
            metrics["replay"].append(
                {
                    "week": history[i]["timestamp"] // 604800,
                    "method": predicted["method"],
                    "error": round(100 * (predicted["next_price"] - y), 2),
                    "naive": round(100 * (past[-1]["price"] - y), 2),
                }
            )
        n = metrics["evaluation_count"]
        count += n
        for i, metric in enumerate(["mae", "baseline_mae"]):
            totals[i] += n * metrics[metric]
    return {
        "forecasts": count,
        "mae": round(totals[0] / count, 4),
        "baseline_mae": round(totals[1] / count, 4),
        "series": scores,
    }


if __name__ == "__main__":
    cache = Path(sys.argv[1] if len(sys.argv) > 1 else ".local/external")
    cache.mkdir(exist_ok=True, parents=True)
    report = {
        "wdc": transfer(load(cache, "wdc.zip")),
        "orange_juice": temporal(load(cache, "OJ.csv")),
    }
    Path(__file__).with_name("external_metrics.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf8"
    )
    print(
        report["wdc"],
        {k: v for k, v in report["orange_juice"].items() if k != "series"},
    )
