"""Run from the repo root. Validation selects a cutoff, the gold set only reports."""

import gzip
import json
from pathlib import Path
import sys
import zipfile
import numpy as np
from sklearn.ensemble import GradientBoostingClassifier
from external_eval import load
from .train import summarize
from .features import canonical
from .weblink import ROOT, features, score, compare_web


def split(z, name):
    rows = [
        json.loads(s)
        for s in gzip.decompress(
            z.read("wdcproducts80cc20rnd" + name + ".json.gz")
        ).splitlines()
    ]
    ids = {r["cluster_id_" + k] for r in rows for k in ("left", "right")}
    return [
        (r["title_left"] or "", r["title_right"] or "", int(r["label"])) for r in rows
    ], ids


def export(clf):
    trees = []
    for item in clf.estimators_[:, 0]:
        t = item.tree_
        trees.append(
            [
                [
                    int(t.feature[i]),
                    float(t.threshold[i]),
                    int(t.children_left[i]),
                    int(t.children_right[i]),
                ]
                if t.children_left[i] != -1
                else [float(t.value[i, 0, 0] * clf.learning_rate)]
                for i in range(t.node_count)
            ]
        )
    return {
        "bias": float(clf._raw_predict_init(np.zeros((1, clf.n_features_in_)))[0, 0]),
        "trees": trees,
    }


def choose(labels, scores):
    candidates = []
    for i in range(15, 100):
        m = summarize(labels, ["match" if s >= i / 100 else "reject" for s in scores])
        if m["precision"] >= 0.61:
            candidates.append((m["recall"], m["precision"], i / 100))
    if not candidates:
        raise ValueError("No cutoff met the validation precision floor")
    return max(candidates)[2]


def main(folder):
    folder.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(load(folder, "wdc.zip")) as z:
        train, tids = split(z, "000un_train_large")
        val, vids = split(z, "000un_valid_large")
        x = np.asarray([features(a, b) for a, b, y in train])
        clf = GradientBoostingClassifier(
            n_estimators=160,
            learning_rate=0.075,
            max_depth=4,
            min_samples_leaf=24,
            random_state=42,
        )
        clf.fit(x, [y for a, b, y in train])
        model = export(clf)
        vx = [features(a, b) for a, b, y in val]
        scores = [score(row, model) for row in vx]
        np.testing.assert_allclose(scores, clf.predict_proba(vx)[:, 1], atol=1e-6)
        model["cutoff"] = choose([y for a, b, y in val], scores)

        def evaluate(rows):
            return summarize(
                [y for a, b, y in rows],
                [compare_web(a, b, model)["decision"] for a, b, y in rows],
            )

        report = {
            "threshold": model["cutoff"],
            "train": len(train),
            "validation": len(val),
            "validation_scores": evaluate(val),
        }
        print(report, flush=True)
        if "--validation-only" in sys.argv:
            return
        test, ids = split(z, "100un_gs")
        assert ids.isdisjoint(tids | vids)
        known = {canonical(t) for a, b, y in train + val for t in (a, b)}
        clean = [
            (a, b, y) for a, b, y in test if not {canonical(a), canonical(b)} & known
        ]
        report.update(
            test=len(test),
            test_products=len(ids),
            model=evaluate(test),
            excluded_title_overlap=len(test) - len(clean),
            without_title_overlap=evaluate(clean),
            training_scores=evaluate(train),
        )
        print(report)
        (ROOT / "weblink.json").write_text(
            json.dumps(model, separators=(",", ":")) + "\n", encoding="utf8"
        )
        (ROOT / "weblink_metrics.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf8"
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
