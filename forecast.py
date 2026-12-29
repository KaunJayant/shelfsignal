"""One-observation price forecasts with chronological model selection."""

from collections import defaultdict, deque
from decimal import Decimal, ROUND_HALF_UP
from itertools import combinations
from statistics import fmean, median

MIN_HISTORY = 10
WINDOW = 7
FIRST_ORIGIN = 5
WARMUP = 2
PERSISTENCE = "persistence"


def _cents(price):
    return float(Decimal(str(price)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _observations(history):
    """Collapse simultaneous quotes to one price without inventing missing rows."""
    grouped = {}
    for row in history:
        if (
            not isinstance(row, dict)
            or type(row.get("timestamp")) is not int
            or not -62_135_596_800 <= row["timestamp"] <= 253_402_300_799
        ):
            raise ValueError(
                "Each observation needs an integer Unix timestamp in seconds."
            )
        price = row.get("price")
        if type(price) not in (int, float) or not 0.01 <= price <= 1_000_000_000:
            raise ValueError(
                "Each observation needs a price between 0.01 and 1000000000."
            )
        grouped.setdefault(row["timestamp"], []).append(price)
    return [(t, _cents(median(values))) for t, values in sorted(grouped.items())]


def _candidates(window):
    """Use elapsed time for trend fitting and only past gaps for the next horizon."""
    gaps = [b[0] - a[0] for a, b in zip(window, window[1:])]
    horizon = max(1, round(median(gaps)))
    slope = median(
        (y2 - y1) / (t2 - t1) for (t1, y1), (t2, y2) in combinations(window, 2)
    )
    last_time, last_price = window[-1]
    trend = median(y + slope * (last_time + horizon - t) for t, y in window)
    if trend < 0.01:
        trend = last_price
    return {
        PERSISTENCE: last_price,
        "median": _cents(median(y for _, y in window)),
        "trend": _cents(trend),
    }, horizon


def forecast(history: list[dict]) -> dict:
    """Forecast the next recorded price for one comparable series.

    Each earlier forecast is selected before scoring it against the next row.
    MAE measures that adaptive procedure, including its mistakes after a regime
    change. A gain of 5% or less favors persistence.
    """
    rows = _observations(history)
    count = len(rows)
    if count < MIN_HISTORY:
        return {
            "status": "insufficient",
            "count": count,
            "next_price": None,
            "method": None,
            "mae": None,
            "baseline_mae": None,
            "horizon_seconds": None,
            "evaluation_count": 0,
            "message": f"Need {MIN_HISTORY} distinct observation times. Found {count}.",
        }

    recent = defaultdict(lambda: deque(maxlen=12))
    chosen_errors, baseline_errors = [], []
    for end in range(FIRST_ORIGIN, count + 1):
        predictions, horizon = _candidates(rows[max(0, end - WINDOW) : end])
        method = PERSISTENCE
        if end >= FIRST_ORIGIN + WARMUP:
            scores = {name: fmean(errors) for name, errors in recent.items()}
            best = min(scores, key=scores.get)
            if scores[best] < 0.95 * scores[PERSISTENCE]:
                method = best
        if end == count:
            break

        actual = rows[end][1]
        errors = {name: abs(price - actual) for name, price in predictions.items()}
        if end >= FIRST_ORIGIN + WARMUP:
            chosen_errors.append(errors[method])
            baseline_errors.append(errors[PERSISTENCE])
        for name, error in errors.items():
            recent[name].append(error)

    descriptions = {
        PERSISTENCE: "Use the latest price.",
        "median": "Use the median of the last seven prices.",
        "trend": "Project the median slope across the last seven observations.",
    }
    return {
        "status": "ready",
        "count": count,
        "next_price": predictions[method],
        "method": method,
        "mae": round(fmean(chosen_errors), 4),
        "baseline_mae": round(fmean(baseline_errors), 4),
        "horizon_seconds": horizon,
        "evaluation_count": len(chosen_errors),
        "message": descriptions[method],
    }
