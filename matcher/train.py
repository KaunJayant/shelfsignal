"""Train and evaluate with python -m matcher.train --data <cache>."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import urllib.request
from collections import defaultdict
from pathlib import Path

from . import assess
from .baseline import is_likely_match
from .features import canonical, measures, parse

REVISION = "48916bf09205756a2948a30ec0275ac2e394288d"
SOURCE = f"https://github.com/dedupeio/dedupe-examples/tree/{REVISION}/record_linkage_example"
HASHES = {
    "Abt": "98ee245f1c831138525f48d7cf31394e53c97e9520301116dccb171666942ebe",
    "Buy": "a31023d7f02fd696d424d246f988fe5b80b41ab24b020592a6b1442c1ea26299",
}
TOP_K = 10
SEED = 42
OUT = Path(__file__).parent


def read_catalog(cache, side):
    path = cache / f"AbtBuy_{side}.csv"
    if not path.exists():
        url = f"https://raw.githubusercontent.com/dedupeio/dedupe-examples/{REVISION}/record_linkage_example/{path.name}"
        with urllib.request.urlopen(url, timeout=45) as response:
            data = response.read()
    else:
        data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != HASHES[side]:
        raise ValueError(f"Unexpected contents for {path.name}")
    if not path.exists():
        path.write_bytes(data)
    with path.open(encoding="utf8", newline="") as stream:
        return [(row["unique_id"], row["title"]) for row in csv.DictReader(stream)]


def partition(left, right):
    """Join repeated IDs and normalized duplicate titles before assigning folds."""
    titles = defaultdict(set)
    groups = {}
    for key, title in left + right:
        if not key or not title.strip():
            raise ValueError("Each record needs an entity ID and title")
        titles[canonical(title)].add(key)
        groups[key] = {key}
    for keys in titles.values():
        merged = set().union(*(groups[key] for key in keys))
        for key in merged:
            groups[key] = merged

    blocks = sorted({tuple(sorted(g)) for g in groups.values()})
    random.Random(SEED).shuffle(blocks)
    start, end = int(len(blocks) * 0.6), int(len(blocks) * 0.8)
    partitions = {}
    seen_ids, seen_titles = set(), set()
    for name, bucket in zip(
        ("train", "validation", "test"),
        (blocks[:start], blocks[start:end], blocks[end:]),
    ):
        keys = {key for g in bucket for key in g}
        a = [row for row in left if row[0] in keys]
        b = [row for row in right if row[0] in keys]
        current_titles = {canonical(t) for _, t in a + b}
        assert seen_ids.isdisjoint(keys) and seen_titles.isdisjoint(current_titles)
        seen_ids.update(keys)
        seen_titles.update(current_titles)
        partitions[name] = (a, b)
    return partitions


def candidates(a, b):
    """Retrieve title neighbors before checking labels. Preserve missed positives for scoring."""
    from sklearn.feature_extraction.text import TfidfVectorizer

    query = [canonical(t) for _, t in a]
    catalog = [canonical(t) for _, t in b]
    vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 4))
    matrix = vectorizer.fit_transform(catalog)
    sims = (vectorizer.transform(query) @ matrix.T).toarray()
    pairs = []
    missed = 0
    for (key, title), similarities in zip(a, sims):
        # Break ties lexically. File ordering in this snapshot is correlated with labels.
        closest = sorted(range(len(b)), key=lambda j: (-similarities[j], catalog[j]))[
            :TOP_K
        ]
        positives = {j for j, (other, _) in enumerate(b) if other == key}
        missed += len(positives.difference(closest))
        for j in sorted(positives.union(closest)):
            pairs.append((title, b[j][1], int(j in positives)))
    positives = sum(y for _, _, y in pairs)
    counts = {
        "pairs": len(pairs),
        "positives": positives,
        "negatives": len(pairs) - positives,
        "left": len(a),
        "right": len(b),
        "retrieval_misses": missed,
        "recall_at_10": round(1 - missed / positives, 6),
    }
    return pairs, counts


def fit(pairs):
    from sklearn.linear_model import LogisticRegression

    rows = [measures(parse(a), parse(b)) for a, b, _ in pairs]
    x = [list(row.values()) for row in rows]
    clf = LogisticRegression(max_iter=1000, C=1.0, solver="lbfgs", tol=1e-8)
    clf.fit(x, [y for _, _, y in pairs])
    return {
        "intercept": float(clf.intercept_[0]),
        "weights": dict(zip(rows[0], clf.coef_[0].tolist())),
        "thresholds": {"match": 0.01, "review": 0.01},
    }


def summarize(labels, decisions):
    tp = sum(y == 1 and d == "match" for y, d in zip(labels, decisions))
    fp = sum(y == 0 and d == "match" for y, d in zip(labels, decisions))
    fn, tn = sum(labels) - tp, len(labels) - sum(labels) - fp
    review_positives = sum(y for y, d in zip(labels, decisions) if d == "review")
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "reviews": decisions.count("review"),
        "review_positives": review_positives,
        "precision": round(tp / max(tp + fp, 1), 6),
        "recall": round(tp / max(tp + fn, 1), 6),
        "f1": round(2 * tp / max(2 * tp + fp + fn, 1), 6),
    }


def best_cutoff(labels, scores, precision_floor=0.0):
    """Optimize validation F1. Drop the precision floor only when infeasible."""
    options = []
    for i in range(5, 100):
        decisions = ["match" if score >= i / 100 else "reject" for score in scores]
        summary = summarize(labels, decisions)
        options.append((summary["precision"] >= precision_floor, summary["f1"], -i))
    return -max(options)[2] / 100


def choose_thresholds(model, pairs):
    labels = [y for _, _, y in pairs]
    rows = [assess(a, b, model) for a, b, _ in pairs]
    # At the provisional .01 cutoff, anything below the grid or held for
    # manual review must remain ineligible for automatic acceptance.
    eligible = [r["score"] if r["decision"] == "match" else 0.0 for r in rows]
    threshold = best_cutoff(labels, eligible, precision_floor=0.95)
    jaccard = best_cutoff(labels, [r["features"]["token_jaccard"] for r in rows])
    curve = []
    for cutoff in range(5, 100):
        counts = summarize(
            labels,
            ["match" if score >= cutoff / 100 else "reject" for score in eligible],
        )
        curve.append({"cutoff": cutoff, "tp": counts["tp"], "fp": counts["fp"]})
    return {"match": threshold, "review": min(0.15, threshold / 2)}, jaccard, curve


def evaluate(pairs, model, jaccard_threshold):
    labels = [y for _, _, y in pairs]
    rows = [assess(a, b, model) for a, b, _ in pairs]
    decisions = [r["decision"] for r in rows]
    jaccard = [
        "match" if r["features"]["token_jaccard"] >= jaccard_threshold else "reject"
        for r in rows
    ]
    baseline = ["match" if is_likely_match(a, b) else "reject" for a, b, _ in pairs]
    return {
        "model": summarize(labels, decisions),
        "baseline": summarize(labels, baseline),
        "jaccard": summarize(labels, jaccard),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path(".local/abt-buy"))
    parser.add_argument("--validation-only", action="store_true")
    args = parser.parse_args()
    args.data.mkdir(parents=True, exist_ok=True)
    partitions = partition(
        read_catalog(args.data, "Abt"), read_catalog(args.data, "Buy")
    )
    train, n_train = candidates(*partitions["train"])
    validation, n_valid = candidates(*partitions["validation"])
    model = fit(train)
    model["thresholds"], jaccard, curve = choose_thresholds(model, validation)
    results = {
        "dataset": "Abt–Buy",
        "source": SOURCE,
        "seed": SEED,
        "top_k": TOP_K,
        "train": n_train,
        "validation": n_valid,
        "thresholds": model["thresholds"],
        "jaccard_threshold": jaccard,
        "validation_scores": evaluate(validation, model, jaccard),
        "validation_curve": curve,
    }
    if args.validation_only:
        print(json.dumps(results, indent=2))
        print(json.dumps(model, indent=2))
        return
    test, results["test"] = candidates(*partitions["test"])
    results.update(evaluate(test, model, jaccard))
    for name, record in (("weights", model), ("metrics", results)):
        (OUT / f"{name}.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
