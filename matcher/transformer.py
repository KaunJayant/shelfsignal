"""Optional CPU inference for a supervised title alignment transformer.

Training uses PyTorch. Serving uses a small set of numeric arrays and NumPy.
"""

from __future__ import annotations

import math
import re
from functools import lru_cache
from pathlib import Path

from .features import ambiguous, conflict, parse

ROOT = Path(__file__).parent
NAME = "Title Transformer"
HEADS = 2
WIDTH = 16
EPS = 1e-5


def _tokens(title):
    # Keep model numbers when long titles need truncation.
    words = sorted(title.words, key=lambda w: (w not in title.models, -len(w), w))
    tokens = []
    for word in words[:32]:
        padded = f" {word} "
        grams = {padded[i : i + 2] for i in range(len(padded) - 1)}
        numbers = set(re.findall(r"\d+", word))
        tokens.append((word, grams, numbers))
    return tokens


def _align(source, target, left, right):
    """Represent one token by its correspondence to the other title."""
    for word, grams, numbers in left:
        overlap = max(
            (2 * len(grams & g) / (len(grams) + len(g)) for _, g, _ in right),
            default=0,
        )
        yield (
            min(len(word), 16) / 16,
            word == source.lead,
            word in source.models,
            word.isdigit(),
            bool(numbers),
            sum(c.isdigit() for c in word) / len(word),
            word in target.words,
            word == target.lead,
            bool(numbers & target.numbers),
            bool(numbers) and numbers <= target.numbers,
            any(len(n) >= 3 for n in numbers & target.numbers),
            any(len(word) >= 4 and word in w for w, _, _ in right),
            overlap,
            len(left) / 32,
        )


def encode(a, b):
    """An order-invariant sequence of alignment descriptors, one per token."""
    left, right = _tokens(a), _tokens(b)
    rows = [*_align(a, b, left, right), *_align(b, a, right, left)]
    return sorted(rows)


def _infer(np, weights, rows):
    """Single unpadded sequence. Mirrors the training block in train_transformer."""

    def dense(x, key):
        return x @ weights[key + ".weight"].T + weights[key + ".bias"]

    def normalize(x, key):
        centered = x - x.mean(axis=-1, keepdims=True)
        std = np.sqrt((centered**2).mean(axis=-1, keepdims=True) + EPS)
        return centered / std * weights[key + ".weight"] + weights[key + ".bias"]

    x = dense(np.asarray(rows, dtype=np.float32), "embed")
    depth = WIDTH // HEADS
    qkv = dense(x, "qkv").reshape(len(x), 3, HEADS, depth)
    q, k, v = qkv.transpose(1, 2, 0, 3)
    affinities = (q @ k.swapaxes(-1, -2)) / math.sqrt(depth)
    attention = np.exp(affinities - affinities.max(axis=-1, keepdims=True))
    attention /= attention.sum(axis=-1, keepdims=True)
    context = (attention @ v).transpose(1, 0, 2).reshape(len(x), WIDTH)
    x = normalize(x + dense(context, "project"), "norm1")
    ff = dense(np.maximum(dense(x, "expand"), 0), "reduce")
    x = normalize(x + ff, "norm2")
    logit = float(dense(x.mean(axis=0), "head")[0])
    return round(1 / (1 + math.exp(-logit)), 6)


@lru_cache(maxsize=2)
def _load(web):
    try:
        import numpy as np
    except ImportError as exc:
        raise RuntimeError("Install numpy to enable the title transformer.") from exc
    try:
        with np.load(
            ROOT / ("web_weights.npz" if web else "transformer_weights.npz"),
            allow_pickle=False,
        ) as archive:
            return np, dict(archive)
    except (OSError, ValueError) as exc:
        raise RuntimeError("The title transformer weights are unavailable.") from exc


def _decision(score, caution, threshold):
    if score < min(0.15, threshold / 2):
        return "reject"
    if caution or score < threshold:
        return "review"
    return "match"


def compare_transformer(left: str, right: str, web=False) -> dict:
    """Score a pair with the optional challenger and the same variant safeguards."""
    np, weights = _load(web)
    a, b = parse(left or ""), parse(right or "")
    score = 0.0
    if a.words and b.words and not conflict(a, b):
        score = _infer(np, weights, encode(a, b))
    decision = _decision(score, ambiguous(a, b), float(weights["threshold"]))
    return {
        "model": "Web Transformer" if web else NAME,
        "score": score,
        "decision": decision,
    }
