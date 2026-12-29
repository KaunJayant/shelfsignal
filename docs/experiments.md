# Matching under catalog shift

## Historical decision sensitivity

Earlier versions tested how a single match decision or a removed store changed a price recommendation. These interactive screens are absent from the seller flow. The saved matching evaluations below remain available for review.

## Two training regimes

The [logistic model card](../matcher/README.md) documents retrieval, labels, split construction, model selection and baseline comparisons. In all experiments, a review counts as a negative prediction. Data points within candidate groups are correlated. Counts describe these particular splits.

The [title transformer](../matcher/train_transformer.py) has 2,481 trainable parameters. Each token becomes 14 alignment features against the opposite title, including numeric overlap and character similarity. A two-head self-attention layer, residual connections, normalization, a feed-forward block and masked mean pooling produce a binary logit. Token alignment is symmetric. The model uses up to 32 distinct tokens per title and has no positional embeddings or pretrained language model. PyTorch trains for ten epochs with AdamW and binary cross-entropy. The NumPy runtime checks against PyTorch scores during training with absolute tolerance 0.00001.

- **Abt–Buy.** Training used 6,519 candidate pairs, validation 2,160 and test 2,140. Product IDs and normalized titles are grouped before splitting. The validation cutoff of 0.74 maximized F1 subject to at least 95% precision. The [transformer](../matcher/transformer_metrics.json) accepted 161 true and 3 false matches and missed 53 positives. The [original CMPTR rule](../matcher/baseline.py) targets broader comparability, so the tuned Jaccard baseline is important context.
- **Unfamiliar web catalogs.** The [WDC Products benchmark](https://webdatacommons.org/largescaleproductcorpus/wdc-products/) separates difficult negatives and unseen products. We scored the frozen models on the 80% corner-case, 100% unseen gold split. On 500 positive and 4,000 negative pairs, the Abt–Buy transformer returned 248 true and 302 false positives. [Results](../external_metrics.json)
- **Adaptation.** A second transformer trained from scratch on 19,835 WDC training pairs. Threshold selection used 4,500 validation pairs. We assert that gold cluster IDs appear in neither training nor validation. A preliminary 90% validation precision constraint yielded just 5 validation true positives. We switched to maximum validation F1 and use the result for manual triage. At cutoff 0.55 the [web model](../matcher/web_metrics.json) found 280 true links and 220 false links. The switch happened after inspecting preliminary test results. This comparison is exploratory and needs a fresh independent evaluation before automation.

The seller flow uses Web Link scoring only. Its scores are uncalibrated. All offers require explicit confirmation before they affect pricing. The other models remain in the research files.

## Rolling forecasts

The [ISLR Orange Juice data](https://vincentarelbundock.github.io/Rdatasets/doc/ISLR/OJ.html) gives historical sale prices by week and store. We group sale prices by store, brand and observed week, taking the median within a week. We keep gaps and evaluate the next observed price, not a fixed future date. The [forecast algorithm](forecast.md) follows [rolling-origin evaluation](https://otexts.com/fpptr/tscv.html). Each step only sees earlier observations. Absolute errors are weighted by each series' number of forecasts, using per-series means rounded to four decimal places.

The ten series contributed 430 scored forecasts after seven initial observations per series. The monitor replay starts three observations later to match the live minimum of ten. It shows signed errors, forecast minus observed price, in US cents. The original price rows are not bundled.

## Reproduce

Use an isolated Python 3.13 environment from the project root. The reference training run used PyTorch 2.12.0 CPU. Training overwrites local model artifacts. Restart the server afterward.

```sh
python -m pip install -r requirements-dev.txt -r matcher/requirements.txt
python -m pip install torch==2.12.0
python -m matcher.train
python -m matcher.train_transformer
python -m matcher.test_retrieval --benchmark .local/abt-buy
python external_eval.py
python -m matcher.adapt
python -m tests.replay
```

The [external evaluation](../external_eval.py) verifies the source file hashes before scoring the frozen models. [Adaptation](../matcher/adapt.py) writes its own separate report. Both use the same pinned archive. Small floating-point differences across platforms may change close threshold decisions.

## Generalization audit

After installing the training dependencies above, run these commands from the repository root.

```sh
python -m matcher.audit
python -m matcher.check_transfer
```

The audit uses fixed partition seeds 42–46. Product IDs and canonicalized titles are group-disjoint within each split. The same products can recur across runs. Each run fits fresh weights, keeping the neural initialization seed fixed, and selects its cutoffs on validation pairs. The test search uses the actual retrieval function. Missed true links cannot be inserted as candidates. Scikit-learn recomputes metrics from predictions. The seed-42 predictions are checked against the packaged models and the original counts.

| Seed | Transformer training F1 | Transformer test F1 |
| --- | ---: | ---: |
| 42 | 83.2% | 85.2% |
| 43 | 82.7% | 85.6% |
| 44 | 83.3% | 80.5% |
| 45 | 83.0% | 91.5% |
| 46 | 77.2% | 79.7% |

Mean training and test F1 of 81.9% and 84.5% show no consistent in-domain training advantage. Training includes nine retrieval misses for seed 42 and a larger pool of competing listings. Mean test accuracy is 97.3%, but a system rejecting every candidate already scores 90%. Precision, recall and F1 are more informative. The runs overlap, so their range measures sensitivity to the split rather than statistical confidence. [All counts](../web/audit.json)

In the [larger index check](../web/transfer.json), the original 214 held-out queries search all 1,092 Buy listings. The larger pool includes earlier training distractors and uses the same queries, so this is a stress test. There were four missed links at retrieval, 161 correct accepts and 18 false accepts. Including the retrieval misses in the denominator yields 81.9% F1 and 75.2% recall.

Re-scoring the web model found zero canonical title overlap between the test pairs and the combined training and validation titles. Web F1 was 79.1% on training, 55.8% on validation and 56.0% on test. Positive prevalence differs substantially (42.7% training and 11.1% test), so the full gap cannot be attributed to overfitting. The transfer failure and prior inspection of the test set rule out claiming production generalization. The Abt–Buy title transformer scored 47.2% on WDC without adaptation. Both the web model and the price forecasts remain experimental.

## Web Link

Web Link scores pairs of listing titles with 160 gradient-boosted trees. Inputs capture model numbers, shared or conflicting specifications, colors, suffixes, character fragments and reordered text. A model identifier split by punctuation can still match a compact title. Feature extraction is symmetric. Product IDs, price, store, dataset ordering and benchmark metadata never enter the scorer. Serving uses the bundled JSON and the Python standard library. The training script checks the exported scores against scikit-learn on validation pairs.

### Evaluation protocol

Training used 19,835 labeled pairs from the [WDC Products](https://webdatacommons.org/largescaleproductcorpus/wdc-products/) 80% corner-case split. The 4,500 validation pairs share products with training. We tried different validation precision floors and froze the final policy before scoring the new model on the test split. It maximizes validation recall subject to at least 61% validation precision, with higher precision breaking ties. The chosen cutoff was 0.69. No fallback lowers this constraint. The cutoff is a score threshold, not an estimate of the chance that any individual pair is correct.

The main test contains 500 other products and 4,500 pairs. The team had seen previous models' results here. Zero normalized titles or product IDs overlapped training or validation. For a second check, we took the large 100% unseen split from the extra validation archive, then dropped any pair with a product ID or normalized title in training, validation or the main test. That left 1,569 pairs from 250 products. These are new products within the same benchmark. Store domains may repeat.

| Sample | Model | TP | FP | FN | TN | Precision | Recall | F1 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Main | Web transformer | 280 | 220 | 220 | 3,780 | 56.0% | 56.0% | 56.0% |
| Main | Web Link | 315 | 161 | 185 | 3,839 | 66.2% | 63.0% | 64.5% |
| Extra | Web transformer | 133 | 105 | 117 | 1,214 | 55.9% | 53.2% | 54.5% |
| Extra | Web Link | 155 | 91 | 95 | 1,228 | 63.0% | 62.0% | 62.5% |

Only raw match predictions count as positive. A true match sent to review counts as missed. Review and rejection both count as negative. These scores measure pair classification before any human changes. Retrieval misses, extraction failures and reviewer errors are outside these figures.

Training F1 was 89.2%, validation F1 63.6% and additional-sample F1 62.5%. Class prevalence differs across these splits. There is substantial generalization risk, and overfitting remains possible. On the main test 161 of 476 predicted links were wrong. Monitor opens the pricing desk in Web Link review mode. No web prediction is included in a price without confirmation. The review queue ranks price impact first and uses Web Link score to resolve ties. Existing catalog defaults are unchanged. Further testing should use labeled pairs from target stores and separately measure candidate retrieval.

### Reproduce

Run in the repository root with the normal app dependencies. Both archives are checked against pinned SHA-256 hashes. The audit uses the saved weights. Only the training step requires scikit-learn and rewrites weights.

```sh
python -m matcher.audit_weblink .local/external
python -m pip install scikit-learn==1.9.0
python -m matcher.train_weblink .local/external --validation-only
python -m matcher.train_weblink .local/external
python -m matcher.audit_weblink .local/external
```

[Training report](../matcher/weblink_metrics.json) · [Paired audit](../matcher/web_audit.json)
