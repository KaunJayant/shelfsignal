"""Offline retrieval tests, plus an opt-in check against the training benchmark."""

import json
import math
import sys
import unittest
from pathlib import Path

from matcher.retrieval import retrieve


class RetrievalTests(unittest.TestCase):
    def test_query_order_and_model_normalization(self):
        listings = ["Sony WH1000XM4", "Canon EOS R50", "Sony WH-1000XM5"]
        queries = ["Sony WH 1000 XM5", "canon eos r50"]
        ranked = retrieve(queries, listings, k=2)
        self.assertEqual([j for j, _ in ranked[0]], [2, 0])
        self.assertEqual(ranked[1][0][0], 1)
        self.assertAlmostEqual(ranked[0][0][1], 1.0)
        self.assertAlmostEqual(ranked[1][0][1], 1.0)

    def test_word_padding_duplicate_terms_and_smoothed_idf(self):
        # "a" produces one trigram. "bc" contributes two unique trigrams
        # and one four-gram, each observed in one of two documents.
        result = retrieve(["a"], ["a a bc", "a"])[0]
        self.assertEqual([j for j, _ in result], [1, 0])
        rare_idf = 1 + math.log(3 / 2)
        expected = 2 / math.sqrt(4 + 3 * rare_idf**2)
        self.assertAlmostEqual(result[1][1], expected)

    def test_query_terms_outside_listing_vocabulary_are_ignored(self):
        listings = ["Apple", "Orange"]
        scores = retrieve(["apple", "apple xyz"], listings)
        self.assertEqual(scores[0], scores[1])

    def test_zero_cosines_are_included_and_lexically_ordered(self):
        listings = ["ZZZ", "BCD", "abc", "ABC"]
        self.assertEqual(
            retrieve(["qqq"], listings),
            [[(2, 0.0), (3, 0.0), (1, 0.0), (0, 0.0)]],
        )
        self.assertEqual(retrieve(["qqq"], listings, k=1), [[(2, 0.0)]])

    def test_empty_inputs_and_k_bounds(self):
        self.assertEqual(retrieve([], ["A"]), [])
        self.assertEqual(retrieve(["A", "B"], []), [[], []])
        self.assertEqual(retrieve(["..."], ["--"]), [[(0, 0.0)]])
        self.assertEqual(retrieve(["A"], ["A"], k=0), [[]])
        with self.assertRaises(ValueError):
            retrieve(["A"], ["A"], k=-1)


def verify_benchmark(cache: Path):
    """Check every held-out rank, cosine and aggregate with optional training deps."""
    from sklearn.feature_extraction.text import TfidfVectorizer

    from matcher.features import canonical
    from matcher.train import OUT, TOP_K, evaluate, partition, read_catalog

    a, b = partition(read_catalog(cache, "Abt"), read_catalog(cache, "Buy"))["test"]
    queries = [title for _, title in a]
    listings = [title for _, title in b]
    catalog = [canonical(title) for title in listings]
    reference = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 4))
    matrix = reference.fit_transform(catalog)
    query_matrix = reference.transform([canonical(t) for t in queries])
    cosines = (query_matrix @ matrix.T).toarray()

    results = retrieve(queries, listings, k=TOP_K)
    check = unittest.TestCase()
    check.assertEqual(len(results), len(queries))
    pairs = []
    for i, ranked in enumerate(results):
        expected = sorted(range(len(b)), key=lambda j: (-cosines[i, j], catalog[j]))[
            :TOP_K
        ]
        check.assertEqual([j for j, _ in ranked], expected)
        for j, score in ranked:
            check.assertAlmostEqual(score, cosines[i, j], delta=1e-12)
            pairs.append((queries[i], listings[j], int(a[i][0] == b[j][0])))

    report = json.loads((OUT / "metrics.json").read_text(encoding="utf8"))
    model = json.loads((OUT / "weights.json").read_text(encoding="utf8"))
    check.assertEqual(len(pairs), report["test"]["pairs"])
    check.assertEqual(sum(y for _, _, y in pairs), report["test"]["positives"])
    scores = evaluate(pairs, model, report["jaccard_threshold"])
    for method, summary in scores.items():
        check.assertEqual(summary, report[method])
    print(f"Verified {len(pairs)} held-out ranks, cosines and all three methods.")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--benchmark"]:
        cache = Path(sys.argv[2] if len(sys.argv) > 2 else ".local/abt-buy")
        cache.mkdir(parents=True, exist_ok=True)
        verify_benchmark(cache)
    else:
        unittest.main()
