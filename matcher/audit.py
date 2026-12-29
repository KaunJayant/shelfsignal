"""Re-fit both models across fixed group splits. Never overwrite production weights."""

from pathlib import Path
import json
import sys
from statistics import mean
from itertools import combinations
from sklearn.metrics import (
    accuracy_score,
    precision_recall_fscore_support,
    confusion_matrix,
)
from . import train, train_transformer as neural, assess
from .features import canonical
from .retrieval import retrieve
from .baseline import is_likely_match
from .transformer import compare_transformer
from . import compare


def metrics(y, pred, missing=0):
    p, r, f, _ = precision_recall_fscore_support(
        y, pred, average="binary", zero_division=0
    )
    tn, fp, fn, tp = confusion_matrix(y, pred, labels=[0, 1]).ravel().tolist()
    return dict(
        tp=tp,
        fp=fp,
        tn=tn,
        fn=fn,
        accuracy=round(float(accuracy_score(y, pred)), 6),
        precision=round(float(p), 6),
        recall=round(float(r), 6),
        f1=round(float(f), 6),
        end_to_end_recall=round(tp / (tp + fn + missing), 6),
        end_to_end_f1=round(2 * tp / (2 * tp + fp + fn + missing), 6),
    )


def audit(seed, catalogs):
    train.SEED = seed
    splits = train.partition(*catalogs)
    for (a, b), (c, d) in combinations(splits.values(), 2):
        for field in (lambda row: row[0], lambda row: canonical(row[1])):
            if {field(row) for row in a + b} & {field(row) for row in c + d}:
                raise RuntimeError("Group leakage")
    fitting, _ = train.candidates(*splits["train"])
    val, _ = train.candidates(*splits["validation"])
    lr = train.fit(fitting)
    lr["thresholds"], jac, _ = train.choose_thresholds(lr, val)
    net = neural.fit(fitting)
    weights = {name: t.numpy() for name, t in net.state_dict().items()}
    eligible = [
        s if not caution else 0 for s, caution in neural.score(net, weights, val)
    ]
    threshold = train.best_cutoff([y for _, _, y in val], eligible, 0.95)
    result = {
        "seed": seed,
        "lr_cutoff": lr["thresholds"]["match"],
        "transformer_cutoff": threshold,
    }
    for key, pairs in [("train", fitting), ("validation", val), ("test", None)]:
        misses = 0
        if key == "test":
            a, b = splits["test"]
            neighbors = retrieve([t for _, t in a], [t for _, t in b])
            pairs = [
                (t, b[j][1], int(k == b[j][0]))
                for (k, t), ranked in zip(a, neighbors)
                for j, _ in ranked
            ]
            misses = sum(k == other for k, _ in a for other, _ in b) - sum(
                y for _, _, y in pairs
            )
            result["missed_by_search"] = misses
        labels = [y for _, _, y in pairs]
        logistic = [assess(a, b, lr) for a, b, _ in pairs]
        transformer = [
            s >= threshold and not caution
            for s, caution in neural.score(net, weights, pairs)
        ]
        result[key] = {
            "transformer": metrics(labels, transformer, misses),
            "logistic": metrics(
                labels, [r["decision"] == "match" for r in logistic], misses
            ),
        }
        if key == "test":
            result[key]["cmptr"] = metrics(
                labels, [is_likely_match(a, b) for a, b, _ in pairs], misses
            )
            result[key]["jaccard"] = metrics(
                labels,
                [r["features"]["token_jaccard"] >= jac for r in logistic],
                misses,
            )
            if seed == 42:
                assert transformer == [
                    compare_transformer(a, b)["decision"] == "match"
                    for a, b, _ in pairs
                ]
                assert [r["decision"] for r in logistic] == [
                    compare(a, b)["decision"] for a, b, _ in pairs
                ]
                for method, filename, section in [
                    ("transformer", "transformer_metrics", "model"),
                    ("logistic", "metrics", "model"),
                    ("cmptr", "metrics", "baseline"),
                    ("jaccard", "metrics", "jaccard"),
                ]:
                    saved = json.loads(
                        (train.OUT / (filename + ".json")).read_text(encoding="utf8")
                    )[section]
                    for field in ["precision", "recall", "f1", "tp", "tn", "fp", "fn"]:
                        assert saved[field] == result[key][method][field], (
                            field,
                            method,
                        )
    print(
        seed,
        result["train"]["transformer"]["f1"],
        result["test"]["transformer"],
        flush=True,
    )
    return result


if __name__ == "__main__":
    cache = Path(sys.argv[1] if len(sys.argv) > 1 else ".local/abt-buy")
    cache.mkdir(exist_ok=True, parents=True)
    catalogs = [train.read_catalog(cache, s) for s in ("Abt", "Buy")]
    results = [audit(i, catalogs) for i in range(42, 47)]
    summary = {
        m: {
            k: round(mean(r["test"][m][k] for r in results), 6)
            for k in (
                "accuracy",
                "precision",
                "recall",
                "f1",
                "end_to_end_recall",
                "end_to_end_f1",
            )
        }
        for m in results[0]["test"]
    }
    report = {
        "runs": results,
        "mean": summary,
        "notes": "Five overlapping product-group splits. Accuracy is for retrieved pairs only. End-to-end recall and F1 count retrieval misses as false negatives.",
    }
    (train.OUT.parent / "web" / "audit.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf8"
    )
    print(summary)
