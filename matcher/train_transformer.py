"""Train an optional title transformer on the same split as the logistic model."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
import torch
from torch import nn

from .features import ambiguous, conflict, parse
from .train import (
    SEED,
    SOURCE,
    TOP_K,
    best_cutoff,
    candidates,
    partition,
    read_catalog,
    summarize,
)
from .transformer import EPS, HEADS, NAME, ROOT, WIDTH, _decision, _infer, encode

EPOCHS = 10
BATCH = 128


class TitleTransformer(nn.Module):
    """One encoder block with a pooled binary classification head."""

    def __init__(self, inputs):
        super().__init__()
        self.embed = nn.Linear(inputs, WIDTH)
        self.qkv = nn.Linear(WIDTH, 3 * WIDTH)
        self.project = nn.Linear(WIDTH, WIDTH)
        self.norm1 = nn.LayerNorm(WIDTH, eps=EPS)
        self.expand = nn.Linear(WIDTH, 2 * WIDTH)
        self.reduce = nn.Linear(2 * WIDTH, WIDTH)
        self.norm2 = nn.LayerNorm(WIDTH, eps=EPS)
        self.head = nn.Linear(WIDTH, 1)

    def forward(self, rows, valid):
        x = self.embed(rows)
        batch, tokens, _ = x.shape
        depth = WIDTH // HEADS
        parts = self.qkv(x).reshape(batch, tokens, 3, HEADS, depth)
        q, k, v = parts.permute(2, 0, 3, 1, 4)
        logits = (q @ k.transpose(-1, -2)) / math.sqrt(depth)
        attention = logits.masked_fill(~valid[:, None, None, :], -torch.inf).softmax(-1)
        context = (attention @ v).transpose(1, 2).reshape(batch, tokens, WIDTH)
        x = self.norm1(x + self.project(context))
        x = self.norm2(x + self.reduce(self.expand(x).relu()))
        pooled = (x * valid.unsqueeze(-1)).sum(1) / valid.sum(1, keepdim=True)
        return self.head(pooled).squeeze(-1)


def tensorize(pairs):
    sequences, flags = [], []
    for left, right, _ in pairs:
        a, b = parse(left), parse(right)
        sequences.append(encode(a, b))
        flags.append((bool(conflict(a, b)), bool(ambiguous(a, b))))
    lengths = torch.tensor([len(seq) for seq in sequences])
    valid = torch.arange(lengths.max())[None, :] < lengths[:, None]
    padded = torch.nn.utils.rnn.pad_sequence(
        [torch.tensor(seq, dtype=torch.float32) for seq in sequences], batch_first=True
    )
    return padded, valid, flags


def fit(pairs):
    torch.set_num_threads(1)
    torch.manual_seed(SEED)
    torch.use_deterministic_algorithms(True)
    data, mask, _ = tensorize(pairs)
    y = torch.tensor([label for _, _, label in pairs], dtype=torch.float32)
    net = TitleTransformer(data.shape[-1])
    optimizer = torch.optim.AdamW(net.parameters(), lr=0.003)
    loss = nn.BCEWithLogitsLoss()
    for _ in range(EPOCHS):
        for ids in torch.randperm(len(pairs)).split(BATCH):
            optimizer.zero_grad(set_to_none=True)
            error = loss(net(data[ids], mask[ids]), y[ids])
            error.backward()
            optimizer.step()
    return net.eval()


def score(net, weights, pairs):
    """Use the serving path for reporting and check every score against PyTorch."""
    data, valid, flags = tensorize(pairs)
    with torch.no_grad():
        reference = torch.cat(
            [
                net(x, mask).sigmoid()
                for x, mask in zip(data.split(BATCH), valid.split(BATCH))
            ]
        ).numpy()
    scores = [_infer(np, weights, x[m].numpy()) for x, m in zip(data, valid)]
    np.testing.assert_allclose(scores, reference, rtol=0, atol=1e-5)
    return [(0.0 if veto else s, review) for s, (veto, review) in zip(scores, flags)]


def evaluate(pairs, predictions, threshold):
    labels = [label for _, _, label in pairs]
    decisions = [_decision(s, caution, threshold) for s, caution in predictions]
    return summarize(labels, decisions)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path(".local/abt-buy"))
    parser.add_argument("--validation-only", action="store_true")
    args = parser.parse_args()
    args.data.mkdir(parents=True, exist_ok=True)
    splits = partition(read_catalog(args.data, "Abt"), read_catalog(args.data, "Buy"))
    train, n_train = candidates(*splits["train"])
    validation, n_valid = candidates(*splits["validation"])
    net = fit(train)
    weights = {name: t.numpy() for name, t in net.state_dict().items()}
    predictions = score(net, weights, validation)
    eligible = [0 if caution else s for s, caution in predictions]
    threshold = best_cutoff(
        [label for _, _, label in validation], eligible, precision_floor=0.95
    )
    report = {
        "name": NAME,
        "dataset": "Abt–Buy",
        "source": SOURCE,
        "seed": SEED,
        "top_k": TOP_K,
        "epochs": EPOCHS,
        "heads": HEADS,
        "width": WIDTH,
        "parameters": sum(t.numel() for t in net.parameters()),
        "train": n_train,
        "validation": n_valid,
        "thresholds": {"match": threshold, "review": min(0.15, threshold / 2)},
        "validation_scores": evaluate(validation, predictions, threshold),
    }
    if not args.validation_only:
        test, report["test"] = candidates(*splits["test"])
        report["model"] = evaluate(test, score(net, weights, test), threshold)
        np.savez_compressed(
            ROOT / "transformer_weights.npz", threshold=threshold, **weights
        )
        (ROOT / "transformer_metrics.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
