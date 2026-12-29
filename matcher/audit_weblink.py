"""Compare frozen web models on unseen products, including an extra independent slice."""

import io
import json
import gzip
import sys
from pathlib import Path
import zipfile

from external_eval import load
from .features import canonical
from .train import summarize
from .transformer import compare_transformer
from .weblink import ROOT, compare_web


def raw(z, name):
    return [
        json.loads(s)
        for s in gzip.decompress(
            z.read("wdcproducts80cc20rnd" + name + ".json.gz")
        ).splitlines()
    ]


def run(folder):
    folder.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(load(folder, "wdc.zip")) as z:
        known = raw(z, "000un_train_large") + raw(z, "000un_valid_large")
        gold = raw(z, "100un_gs")
    with zipfile.ZipFile(load(folder, "val_pair.zip")) as bundle:
        with zipfile.ZipFile(io.BytesIO(bundle.read("80pair_addvalid.zip"))) as z:
            extra = raw(z, "100un_valid_large")

    def ids(rows):
        return {r["cluster_id_" + k] for r in rows for k in ("left", "right")}

    def titles(r):
        return [r["title_" + k] or "" for k in ("left", "right")]

    def normalized(rows):
        return {canonical(t) for r in rows for t in titles(r)}

    assert ids(known).isdisjoint(ids(gold))
    seen = ids(known + gold)
    seen_titles = normalized(known + gold)
    fresh = [
        r
        for r in extra
        if ids([r]).isdisjoint(seen) and normalized([r]).isdisjoint(seen_titles)
    ]

    def check(rows):
        labels = [int(r["label"]) for r in rows]

        def evaluate(fn):
            return summarize(labels, [fn(*titles(r))["decision"] for r in rows])

        return {
            "products": len(ids(rows)),
            "pairs": len(rows),
            "positives": sum(labels),
            "transformer": evaluate(lambda a, b: compare_transformer(a, b, True)),
            "weblink": evaluate(compare_web),
        }

    report = {"gold": check(gold), "extra": check(fresh)}
    assert (
        report["gold"]["weblink"]
        == json.loads((ROOT / "weblink_metrics.json").read_text())["model"]
    )
    assert (
        report["gold"]["transformer"]
        == json.loads((ROOT / "web_metrics.json").read_text())["model"]
    )
    (ROOT / "web_audit.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf8"
    )
    print(report)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
