"""Symmetric, title-only features and portable gradient-boosted tree inference."""

from difflib import SequenceMatcher
from .features import parse
from functools import lru_cache
import json
import math
from pathlib import Path
import re
import unicodedata

ROOT = Path(__file__).parent
UNIT = r"(?:[kmgt][bo]|[mg]hz|mah|mm|cm|ml|inch|tb|w|kg|gbps)"
COLORS = set(
    "black white blue red yellow green grey pink purple orange silver gold brown".split()
)
EDITIONS = set(
    "pro max mini plus lite ultra sport air se xl ti super wireless refurbished renewed".split()
)


def grams(s, n):
    return {s[i : i + n] for i in range(len(s) - n + 1)}


@lru_cache(maxsize=4096)
def parts(title):
    s = unicodedata.normalize("NFKD", title.casefold())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"(?<=\d),(?=\d)", ".", s).replace("gray", "grey")
    s = re.sub(r"(\d)\s*([kmgt])o\b", r"\1\2b", s)
    s = re.sub(r"(\d)\s+(" + UNIT + r")\b", r"\1\2", s)
    words = re.findall(r"[^\W_]+(?:\.\d+)?", s)
    compact = "".join(words)
    terms = set(words)
    numbers = set(re.findall(r"\d+(?:\.\d+)?", s))
    numeric = {w for w in terms if re.search(r"\d", w)}
    codes = {w for w in numeric if re.search(r"[^\W\d_]", w)}
    specs = set(re.findall(r"\d+(?:\.\d+)?" + UNIT + r"\b", s))
    ids = codes - specs
    return (
        compact,
        words,
        (
            terms,
            {w for w in terms if len(w) >= 4},
            terms - numeric,
            numbers,
            {w for w in numbers if len(w) >= 3},
            numeric,
            codes,
            ids,
            {w for w in ids if len(w) >= 5},
            specs,
            terms & COLORS,
            terms & EDITIONS,
            set(re.findall(r"[^\W\d_]+|\d+", s)),
            grams(compact, 2),
            grams(compact, 3),
            grams(compact, 5),
            set(zip(words, words[1:])),
        ),
    )


def features(left, right):
    a, b = sorted((left or "", right or ""))
    x, u, groups = parts(a)
    y, v, others = parts(b)
    values = [
        int(x == y),
        int(u[:1] == v[:1]),
        int(u[:2] == v[:2]),
        int(u[-1:] == v[-1:]),
        min(len(x), len(y)),
        max(len(x), len(y)),
        abs(len(x) - len(y)),
        min(len(u), len(v)),
        max(len(u), len(v)),
    ]
    for lhs, rhs in zip(groups, others, strict=True):
        lo, hi = sorted((len(lhs), len(rhs)))
        count = len(lhs & rhs)
        values.extend(
            (
                lo,
                hi,
                count,
                lo - count,
                hi - count,
                count / max(1, lo),
                count / max(1, hi),
                count / max(1, hi + lo - count),
            )
        )
    for i in (0, 3, 7):
        lhs, rhs = groups[i], others[i]
        common = lhs & rhs
        values.extend(
            (
                max(map(len, common), default=0),
                max(map(len, lhs ^ rhs), default=0),
                sum(map(len, common)) / max(1, sum(map(len, lhs | rhs))),
            )
        )
        # A split model identifier can occur verbatim within the other compact title.
        hits = [
            [len(w) for w in p if len(w) >= 3 and w in q]
            for p, q in [(lhs, y), (rhs, x)]
        ]
        values.extend(sorted(max(h, default=0) for h in hits))
        values.extend(sorted(len(h) for h in hits))
    for p, q in [(x, y), (" ".join(sorted(u)), " ".join(sorted(v)))]:
        seq = SequenceMatcher(None, p, q, autojunk=False)
        size = seq.find_longest_match().size
        values.extend((size, size / max(1, min(len(p), len(q))), seq.ratio()))
    # Strong evidence can be one letter apart, e.g. 2600 vs 2600X.
    for lhs, rhs in (
        (groups[0], others[0]),
        (groups[5], others[5]),
        (parse(a).models, parse(b).models),
    ):
        pairs = [(w, t) for w in lhs - rhs for t in rhs - lhs]
        values.extend(
            (
                len(lhs & rhs),
                max(map(len, lhs & rhs), default=0),
                max(
                    (
                        len(w)
                        for w, t in pairs
                        if len(w) == len(t) and sum(i != j for i, j in zip(w, t)) == 1
                    ),
                    default=0,
                ),
                max(
                    (min(len(w), len(t)) for w, t in pairs if w in t or t in w),
                    default=0,
                ),
                sum(re.sub(r"\d+", "#", w) == re.sub(r"\d+", "#", t) for w, t in pairs),
            )
        )
    for n in (2, 3, 4):
        shared = {w[:n] for w in u if len(w) >= n} & {w[:n] for w in v if len(w) >= n}
        values.extend((len(shared), len(shared) / max(1, min(len(u), len(v)))))
    return values


@lru_cache(maxsize=1)
def weights():
    return json.loads((ROOT / "weblink.json").read_text(encoding="utf8"))


def score(row, model):
    logit = model["bias"]
    for tree in model["trees"]:
        node = tree[0]
        while len(node) > 1:
            idx, threshold, left, right = node
            node = tree[left if row[idx] <= threshold else right]
        logit += node[0]
    return round(1 / (1 + math.exp(-logit)), 6)


def compare_web(left, right, model=None):
    model = weights() if model is None else model
    value = (
        score(features(left, right), model)
        if parts(left or "")[0] and parts(right or "")[0]
        else 0.0
    )
    decision = (
        "match" if value >= model["cutoff"] else "review" if value >= 0.15 else "reject"
    )
    return {"model": "Web Link", "score": value, "decision": decision}
