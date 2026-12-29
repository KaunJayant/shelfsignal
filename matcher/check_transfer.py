"""Re-score the web model and a larger Abt–Buy index without refitting."""

import json
from pathlib import Path
import sys
import zipfile

from . import compare, train
from .adapt import read
from .audit import metrics
from .features import canonical
from .retrieval import retrieve
from .transformer import compare_transformer
from external_eval import load


def main(folder):
    folder.mkdir(exist_ok=True, parents=True)
    with zipfile.ZipFile(load(folder, "wdc.zip")) as archive:
        fitting, ids = read(archive, "000un_train_large")
        val, valid_ids = read(archive, "000un_valid_large")
        test, test_ids = read(archive, "100un_gs")
    assert test_ids.isdisjoint(ids | valid_ids)

    def web_scores(rows, model):
        return metrics(
            [y for _, _, y in rows],
            [model(a, b)["decision"] == "match" for a, b, _ in rows],
        )

    def web(a, b):
        return compare_transformer(a, b, web=True)

    known = {canonical(t) for a, b, _ in fitting + val for t in (a, b)}
    clean = [(a, b, y) for a, b, y in test if not {canonical(a), canonical(b)} & known]
    summary = {
        "web_train": web_scores(fitting, web),
        "web_validation": web_scores(val, web),
        "web_test": web_scores(test, web),
        "excluded_title_overlap": len(test) - len(clean),
        "web_without_title_overlap": web_scores(clean, web),
        "transfer": web_scores(test, compare_transformer),
        "transfer_logistic": web_scores(test, compare),
    }
    saved = json.loads((train.OUT / "web_metrics.json").read_text(encoding="utf8"))
    frozen = json.loads(
        (train.OUT.parent / "external_metrics.json").read_text(encoding="utf8")
    )["wdc"]
    for key, ref in [
        ("web_validation", saved["validation_scores"]),
        ("web_test", saved["model"]),
        ("transfer", frozen["transformer"]),
        ("transfer_logistic", frozen["logistic"]),
    ]:
        for f in ("precision", "recall", "f1", "tp", "tn", "fp", "fn"):
            assert summary[key][f] == ref[f], (key, f)
    cache = folder / "abt-buy"
    cache.mkdir(exist_ok=True)
    a, b = [train.read_catalog(cache, s) for s in ("Abt", "Buy")]
    queries, _ = train.partition(a, b)["test"]
    ranked = retrieve([t for k, t in queries], [t for k, t in b])
    rows = [
        (t, b[j][1], int(k == b[j][0]))
        for (k, t), r in zip(queries, ranked)
        for j, _ in r
    ]
    labels = [y for _, _, y in rows]
    misses = sum(k == other for k, _ in queries for other, _ in b) - sum(labels)
    summary["large_index"] = {
        "queries": len(queries),
        "catalog": len(b),
        "misses": misses,
        **metrics(
            labels,
            [compare_transformer(t, u)["decision"] == "match" for t, u, _ in rows],
            misses,
        ),
    }
    (train.OUT.parent / "web" / "transfer.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf8"
    )
    print(summary)


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else ".local/external"))
