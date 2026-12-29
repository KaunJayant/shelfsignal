# ShelfSignal title matcher

Given two retail titles, `compare` decides whether they describe the same item closely enough to compare prices. The matcher favors precision because a cheap accessory or older model can distort a price recommendation.

```python
from matcher import compare

pair = compare("Sony WH-1000XM5", "Sony WH 1000 XM5")
print(pair["decision"], pair["score"], pair["reasons"])
# match 0.99401 ['Shared model WH1000XM5']
```

## Finding candidates in separate files

When products and competing listings arrive separately, [retrieval.py](retrieval.py) builds an in-memory index from the listings. Each normalized word is padded with a space at each end, then split into overlapping groups of three and four characters. Common groups receive less weight. Every product title uses the same listing vocabulary and smoothed inverse document frequencies.

```python
from matcher.retrieval import retrieve

products = ["Sony WH-1000XM5"]
listings = ["Sony WH1000XM4", "Sony WH 1000 XM5", "Canon EOS R50"]
neighbors = retrieve(products, listings, k=2)
print([index for index, cosine in neighbors[0]])  # [1, 0]
```

Each query returns up to ten listings by default, ranked by cosine similarity. Each result contains the original zero-based listing index and the cosine. Ties use normalized title and then input order. Even zero-overlap candidates can fill unused slots. The subsequent matcher decides whether the titles describe the same item.

In two-file mode, the API sends competing automatic claims on the same listing to manual review. The benchmark below measures pair decisions before that catalog-wide check. An already paired CSV skips retrieval.

## What the benchmark measures

All three methods received the same 2,140 held-out pairs, including 214 labeled matches. A review counts as a negative prediction. No human corrections enter these numbers.

| Method | Precision | Recall | F1 | TP | FP | FN | TN |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Original CMPTR gate | 25.59% | 96.73% | 0.405 | 207 | 602 | 7 | 1,324 |
| Normalized token Jaccard | 62.88% | 77.57% | 0.695 | 166 | 98 | 48 | 1,828 |
| ShelfSignal, including decision rules | **98.00%** | **68.69%** | **0.808** | 147 | 3 | 67 | 1,923 |

The matcher automatically accepted 150 pairs. Three were incorrect by the source labels. Of the 67 missed links, 45 went to review and 22 were rejected. In total 75 pairs needed review. [Full counts and thresholds](metrics.json) include validation results.

### How the pairs were built

1. The training script reads the [Abt–Buy snapshot from dedupe-examples](https://github.com/dedupeio/dedupe-examples/tree/48916bf09205756a2948a30ec0275ac2e394288d/record_linkage_example) and checks both SHA-256 hashes. A shared `unique_id` labels a positive pair. Five Abt IDs appear twice. All 1,081 Abt rows are kept, producing 1,081 positive pairs across 1,076 shared IDs. Only titles supply evidence. Descriptions, prices and IDs are excluded from the scorer.
2. The split groups shared IDs and duplicate normalized titles transitively across both catalogs. A seeded shuffle (42) assigns about 60%, 20% and 20% of groups to train, validation and test. The script checks that IDs and normalized titles never cross split boundaries.
3. In each split, a character TF-IDF index on that split's Buy titles retrieves ten nearest neighbors per Abt title using cosine similarity over word-boundary trigrams and four-grams. This gives close alternatives as negatives. Equal scores are resolved by normalized title, then input order for identical strings. The scorer also receives any positive pairs missed by retrieval. All nine misses occurred in training.

| Split | Abt rows | Buy rows | Positive pairs | Negative pairs | Retrieval recall at 10 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Train | 651 | 656 | 651 | 5,868 | 98.62% |
| Validation | 216 | 220 | 216 | 1,944 | 100% |
| Test | 214 | 216 | 214 | 1,926 | 100% |

The original CMPTR implementation uses its default category-aware gate and 0.15 similarity cutoff. A second baseline uses ShelfSignal's normalized token Jaccard alone and selects the cutoff with the best validation F1 (0.32). Both searches for a tuned cutoff examine 0.05 through 0.99 in 0.01 steps, breaking ties toward the lower cutoff.

## How decisions work

A regularized logistic regression learns ten symmetric comparisons in [features.py](features.py). These capture word overlap, character similarity, model codes, number agreement and a brand proxy based on the first meaningful word. [weights.json](weights.json) stores the coefficients and cutoffs. Serving uses only Python's standard library.

The automatic match cutoff maximizes validation F1 subject to at least 95% precision. Validation precision reached 97.45% at 0.74. A heuristic review floor of 0.15 reserves uncertain pairs for manual inspection.

- Empty titles or detected conflicts in model, color, capacity, connection type, kit or condition force a zero score and rejection.
- Scores below 0.15 are rejected. Scores from 0.15 up to 0.74 go to review.
- At 0.74 or higher the default is a match. Accessory, edition and other ambiguity checks can still require review.

The returned score measures evidence on this comparison scale. It has no independent probability calibration. Reasons summarize title evidence and decision rules. Use the final decision when selecting offers.

## Limits

This experiment measures pair classification on one split of an older English retail catalog. Candidate sets are small, with about one true match in ten. Other catalogs, languages and match rates may behave differently. A relevant listing ranked below the top ten in a two-file import will never reach the scorer.

Some source labels merge variants a retailer may price separately. For example, ID 634 links two storage capacities to one Buy title. Identical Buy titles can also have different IDs. The evaluation keeps these noisy labels intact. Missing specifications, unfamiliar abbreviations, colors outside the vocabulary and overlapping model codes can all cause mistakes. Verify high-impact pricing changes against the underlying listings.

## Reproduce the run

Run these commands from the repository root. The tests work offline with the supplied JSON artifacts.

```sh
python -m unittest matcher.test_matcher matcher.test_retrieval -v
```

To train, use a fresh Python 3.13 environment. The reference run used Python 3.13.4. The first invocation fetches the two pinned CSVs into the ignored `.local/abt-buy` directory. Use `--data PATH` to point at a local copy of both files.

```sh
python -m pip install -r matcher/requirements.txt
python -m matcher.train --validation-only
python -m matcher.train
```

The last command writes `matcher/weights.json` and `matcher/metrics.json`. Restart any running server to reload the cached model. Floating-point coefficients can vary slightly between numerical libraries and platforms.

After installing the training dependencies, verify the standard-library retrieval implementation against scikit-learn. This checks all 2,140 held-out ranks, their cosines within `1e-12`, and the reported counts and metrics for all three methods.

```sh
python -m matcher.test_retrieval --benchmark .local/abt-buy
```
