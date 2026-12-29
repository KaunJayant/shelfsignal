"""Offline title matching. The JSON model is loaded once, without pickle."""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

from .features import ambiguous, conflict, measures, parse


@lru_cache(maxsize=1)
def _model():
    return json.loads(
        Path(__file__).with_name("weights.json").read_text(encoding="utf8")
    )


def assess(left, right, model):
    """Apply the same model and decision policy in training evaluation and serving."""
    a, b = parse(left), parse(right)
    features = measures(a, b)
    logit = model["intercept"] + sum(
        weight * features[name] for name, weight in model["weights"].items()
    )
    # Apply cutoffs to the same precision used in the API and validation grid.
    score = round(1 / (1 + math.exp(-logit)), 6)
    mismatch = conflict(a, b)
    caution = ambiguous(a, b)
    if not a.words or not b.words:
        score, reason = 0.0, "Missing usable product title"
    elif mismatch:
        score, reason = 0.0, mismatch
    elif caution and score >= model["thresholds"]["review"]:
        reason = caution
    elif a.models & b.models:
        reason = "Shared model " + max(sorted(a.models & b.models), key=len).upper()
    elif a.words == b.words:
        reason = "Same normalized title"
    elif not a.words & b.words:
        reason = "No shared title terms"
    elif features["numeric_disjoint"]:
        reason = "No matching numbers"
    else:
        reason = "Partial title agreement"

    decision = "reject"
    if score >= model["thresholds"]["review"]:
        decision = (
            "review" if caution or score < model["thresholds"]["match"] else "match"
        )
    return {
        "score": score,
        "decision": decision,
        "reasons": [reason],
        "features": {key: round(value, 6) for key, value in features.items()},
    }


def compare(left: str, right: str) -> dict:
    """Return an evidence score, match/review/reject decision and title features."""
    return assess(left or "", right or "", _model())
