"""Train a separate challenger for noisy web catalogs. The gold split never selects weights or cutoffs."""

import gzip
import json
import sys
import zipfile
from pathlib import Path
import numpy as np
from external_eval import load
from .train import best_cutoff
from .train_transformer import fit, score, evaluate
from .transformer import ROOT


def read(archive, suffix):
    rows = [
        json.loads(line)
        for line in gzip.decompress(
            archive.read("wdcproducts80cc20rnd" + suffix + ".json.gz")
        ).splitlines()
    ]
    ids = {r["cluster_id_" + side] for r in rows for side in ("left", "right")}
    return [(r["title_left"], r["title_right"], int(r["label"])) for r in rows], ids


def main():
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else ".local/external")
    folder.mkdir(exist_ok=True, parents=True)
    with zipfile.ZipFile(load(folder, "wdc.zip")) as archive:
        train, train_ids = read(archive, "000un_train_large")
        val, val_ids = read(archive, "000un_valid_large")
        net = fit(train)
        weights = {k: v.numpy() for k, v in net.state_dict().items()}
        preds = score(net, weights, val)
        threshold = best_cutoff(
            [y for _, _, y in val],
            [0 if caution else s for s, caution in preds],
            precision_floor=0.0,
        )
        test, test_ids = read(archive, "100un_gs")
        assert test_ids.isdisjoint(train_ids | val_ids)
        report = {
            "train": len(train),
            "validation": len(val),
            "test": len(test),
            "threshold": threshold,
            "validation_scores": evaluate(val, preds, threshold),
            "model": evaluate(test, score(net, weights, test), threshold),
        }
        print(report)
        np.savez_compressed(ROOT / "web_weights.npz", threshold=threshold, **weights)
        (ROOT / "web_metrics.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf8"
        )


if __name__ == "__main__":
    main()
