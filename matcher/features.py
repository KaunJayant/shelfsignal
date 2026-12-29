"""Symmetric title-only comparisons. Never use source IDs or prices as evidence."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_COLORS = set(
    "white black silver gold pink red blue green orange gray yellow violet beige brown".split()
)
_UNITS = re.compile(
    r"\d+(?:gb|tb|mb|ml|mah|oz|kg|hz|mhz|ghz|w|v|mm|cm|mp|ft|inch|in|pack|port)"
)
_ACCESSORIES = set(
    "cover case adapter cable replacement protector skin sleeve stand charger".split()
)
_EXTRAS = set(
    "for a an the and with of in by new sale online only generation gen".split()
)
_QUALITY = set("renewed refurbished preowned used".split())


def canonical(title: str) -> str:
    text = unicodedata.normalize("NFKC", title).casefold()
    text = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", r"\1", text)
    text = re.sub(r"\busb[\s-]*c\b", "usbc", text)
    text = re.sub(r"\bgrey\b", "gray", text)
    text = re.sub(r"(?<=\d)\s+(?=(?:gb|tb|mb|mm|ml|mah|inch|pack)\b)", "", text)
    # Compact split model numbers, including WH-1000XM5 and WH 1000 XM5.
    text = re.sub(
        r"\b([a-z]{1,3})[\s-]+(\d{3,})[\s-]*([a-z]{1,3}\d+)\b", r"\1\2\3", text
    )
    text = re.sub(
        r"\b[a-z0-9]+(?:-[a-z0-9]+)+\b",
        lambda m: m[0].replace("-", "") if re.search(r"\d", m[0]) else m[0],
        text,
    )
    return " ".join(re.findall(r"[a-z0-9]+", text))


@dataclass
class Title:
    text: str
    words: set[str]
    models: set[str]
    numbers: set[str]
    trigrams: set[str]
    lead: str


def parse(title: str) -> Title:
    text = canonical(title)
    tokens = [w for w in text.split() if w not in _EXTRAS]
    words = set(tokens)
    models = {
        w
        for w in words
        if re.search(r"\d", w)
        and len(w) >= 3
        and (len(w) >= 5 or not w.isdigit())
        and not _UNITS.fullmatch(w)
    }
    numbers = set(re.findall(r"\d+", text))
    grams = {text[i : i + 3] for i in range(len(text) - 2)}
    return Title(text, words, models, numbers, grams, tokens[0] if tokens else "")


def measures(a: Title, b: Title) -> dict[str, float]:
    common = a.words & b.words
    codes = a.models & b.models
    shared_digits = a.numbers & b.numbers
    return {
        "token_jaccard": len(common) / max(1, len(a.words | b.words)),
        "token_coverage": len(common) / max(1, min(len(a.words), len(b.words))),
        "character_dice": 2
        * len(a.trigrams & b.trigrams)
        / max(1, len(a.trigrams) + len(b.trigrams)),
        "model_match": float(bool(codes)),
        "model_disjoint": float(bool(a.models and b.models and not codes)),
        "numeric_match": len(shared_digits) / max(1, len(a.numbers | b.numbers)),
        "numeric_disjoint": float(bool(a.numbers and b.numbers and not shared_digits)),
        "code_containment": float(
            any(
                len(s) >= 4 and s in t
                for left, right in ((a, b), (b, a))
                for s in left.models
                for t in right.models
            )
        ),
        "brand_agreement": float(bool(a.lead and a.lead == b.lead)),
        "long_digit_match": float(any(len(n) >= 3 for n in shared_digits)),
    }


def conflict(a: Title, b: Title) -> str | None:
    """Only explicit incompatibilities veto the statistical comparison."""
    for group, reason in (
        (_COLORS, "Different colors"),
        ({"usbc", "lightning", "microusb"}, "Different connector types"),
        ({"earbuds", "headphones"}, "Different product types"),
        ({"body", "kit"}, "Camera body vs lens kit"),
    ):
        x, y = group & a.words, group & b.words
        if x and y and x.isdisjoint(y):
            return reason
    for unit in (r"\d+(?:gb|tb|mb)", r"\d+pack", r"\d+ml"):
        x = {w for w in a.words if re.fullmatch(unit, w)}
        y = {w for w in b.words if re.fullmatch(unit, w)}
        if x and y and x.isdisjoint(y):
            return "Different capacity or pack size"
    if bool(a.words & _QUALITY) != bool(b.words & _QUALITY):
        return "Different stated condition"
    if not a.models & b.models:
        for x in sorted(a.models):
            for y in sorted(b.models):
                prefix = re.match(r"[a-z]+", x)
                other = re.match(r"[a-z]+", y)
                if (
                    prefix
                    and other
                    and prefix[0] == other[0]
                    and re.findall(r"\d+", x) != re.findall(r"\d+", y)
                ):
                    return "Different model codes"
    if (a.words & b.words) and a.numbers and b.numbers and not a.numbers & b.numbers:
        if any(n in a.words for n in a.numbers) and any(
            n in b.words for n in b.numbers
        ):
            return "Different model numbers"
    return None


def ambiguous(a: Title, b: Title) -> str | None:
    if bool(a.words & _ACCESSORIES) != bool(b.words & _ACCESSORIES):
        return "Check for an accessory listing"
    for variants in (
        {"max", "ultra", "pro", "mini", "plus", "lite"},
        {"kit", "bundle"},
    ):
        if a.words & variants != b.words & variants:
            return "Verify the product edition"
    if not a.numbers and not b.numbers and a.words != b.words:
        return "No model numbers to verify"
    return None
