"""Check published aggregates against the committed confusion counts."""

import json
from pathlib import Path
from statistics import mean
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]


def read(file):
    return json.loads((ROOT / file).read_text(encoding="utf8"))


class AuditTests(TestCase):
    def check_metrics(self, row, missed=0):
        tp, tn, fp, fn = (row[k] for k in ("tp", "tn", "fp", "fn"))
        expected = dict(
            accuracy=(tp + tn) / (tp + tn + fp + fn),
            precision=tp / (tp + fp),
            recall=tp / (tp + fn),
            f1=2 * tp / (2 * tp + fp + fn),
            end_to_end_recall=tp / (tp + fn + missed),
            end_to_end_f1=2 * tp / (2 * tp + fp + fn + missed),
        )
        for key, value in expected.items():
            self.assertAlmostEqual(row[key], value, places=5)

    def test_five_splits(self):
        audit = read("web/audit.json")
        self.assertEqual([r["seed"] for r in audit["runs"]], list(range(42, 47)))
        for run in audit["runs"]:
            for split in ("train", "validation", "test"):
                for summary in run[split].values():
                    self.check_metrics(
                        summary, run["missed_by_search"] if split == "test" else 0
                    )
        for method, row in audit["mean"].items():
            for metric, value in row.items():
                self.assertAlmostEqual(
                    value,
                    mean(r["test"][method][metric] for r in audit["runs"]),
                    places=5,
                )
        original = read("matcher/transformer_metrics.json")["model"]
        for key in ["tp", "fp", "tn", "fn", "f1", "precision", "recall"]:
            self.assertEqual(
                audit["runs"][0]["test"]["transformer"][key], original[key]
            )

    def test_transfer_and_retrieval(self):
        report = read("web/transfer.json")
        for row in report.values():
            if isinstance(row, dict):
                self.check_metrics(row, row.get("misses", 0))
        self.assertLessEqual(
            report["large_index"]["end_to_end_recall"], report["large_index"]["recall"]
        )
        self.assertEqual(
            report["web_test"]["f1"], read("matcher/web_metrics.json")["model"]["f1"]
        )
