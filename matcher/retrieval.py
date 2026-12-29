"""Rank candidate offers by character TF-IDF before the matcher scores each pair."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from heapq import nsmallest

from .features import canonical


def _counts(title: str) -> Counter[str]:
    """Padded word trigrams and four-grams, as in sklearn's char_wb analyzer."""
    counts = Counter()
    for token in title.split():
        word = f" {token} "
        for n in (3, 4):
            counts.update(word[i : i + n] for i in range(len(word) - n + 1))
    return counts


def _vector(counts, idf, order=None):
    # Training's sparse rows store catalog terms in first-seen order and
    # query terms in lexical order. Preserve the same floating-point sums.
    terms = sorted((term for term in counts if term in idf), key=order)
    weights = [(term, counts[term] * idf[term]) for term in terms]
    squared_norm = 0.0
    for _, weight in weights:
        squared_norm += weight * weight
    norm = math.sqrt(squared_norm)
    for term, weight in weights:
        yield term, weight / norm


def retrieve(
    queries: list[str], listings: list[str], k: int = 10
) -> list[list[tuple[int, float]]]:
    """Return up to k (listing index, cosine) pairs per query, including zeroes.

    Only the listing catalog supplies the vocabulary and document frequencies.
    Equal scores are ordered by canonical title and then original input order.
    """
    if k < 0:
        raise ValueError("k must be nonnegative")
    if not queries or not listings or not k:
        return [[] for _ in queries]

    titles = [canonical(title) for title in listings]
    documents = [_counts(title) for title in titles]
    frequencies = Counter(term for doc in documents for term in doc)
    order = {term: i for i, term in enumerate(frequencies)}
    idf = {
        term: math.log((1 + len(documents)) / (1 + freq)) + 1
        for term, freq in frequencies.items()
    }
    postings = defaultdict(list)
    for index, doc in enumerate(documents):
        for term, weight in _vector(doc, idf, order.__getitem__):
            postings[term].append((index, weight))

    results = []
    for query in queries:
        scores = [0.0] * len(listings)
        for term, weight in _vector(_counts(canonical(query)), idf):
            for index, other in postings[term]:
                scores[index] += weight * other
        closest = nsmallest(
            k, range(len(scores)), key=lambda j: (-scores[j], titles[j], j)
        )
        results.append([(j, min(1.0, scores[j])) for j in closest])
    return results
