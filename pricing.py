"""Single-currency, two-decimal retail pricing with a per-offer audit trail.

Extends CMPTR's median-based recommendations and abstention for thin evidence.
All thresholds are explicit policy choices. A suggestion never updates a listing.
"""

from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
from statistics import median, quantiles

CENT = Decimal("0.01")
MIN_STORES = 3
HOLD_BAND = Decimal("0.01")
MAX_RELATIVE_IQR = Decimal("0.40")


def _number(value, field):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"{field} must be numeric") from None
    if not number.is_finite():
        raise ValueError(f"{field} must be finite")
    return number


def _money(value, rounding=ROUND_HALF_UP):
    return value.quantize(CENT, rounding=rounding)


def _select_offers(offers):
    """Keep one available exact match per store, independent of input order."""
    stores = {}
    exclusions = {}
    seen = set()
    for offer in offers:
        key = offer.get("id")
        if not isinstance(key, str) or not key.strip() or key in seen:
            raise ValueError("Each offer needs a unique, nonempty string ID")
        seen.add(key)
        if offer.get("in_stock") is not True:
            exclusions[key] = "Out of stock or unknown stock"
            continue
        if offer.get("decision") != "match":
            exclusions[key] = (
                "Needs review"
                if offer.get("decision") == "review"
                else "Different product"
            )
            continue
        name = offer.get("store")
        if not isinstance(name, str) or not name.strip():
            exclusions[key] = "Missing store"
            continue
        try:
            price = _money(_number(offer.get("price"), "Offer price"))
            score = _number(offer.get("score"), "Match score")
            if price <= 0 or not 0 <= score <= 1:
                raise ValueError
        except (ValueError, InvalidOperation):
            exclusions[key] = "Invalid price or match score"
            continue

        store = " ".join(name.casefold().split())
        # Best match wins. Break ties by price, then stable offer ID.
        stores.setdefault(store, []).append((-score, price, key))

    selected = {}
    for store in sorted(stores):
        winner, *duplicates = sorted(stores[store])
        _, price, key = winner
        selected[key] = price
        for _, _, duplicate in duplicates:
            exclusions[duplicate] = "Duplicate store"

    if len(selected) >= MIN_STORES:
        center = median(selected.values())
        mad = median(abs(q - center) for q in selected.values())
        # About 3.5 scaled MADs, with a 20% cushion for ties or near-ties.
        cutoff = max(Decimal("5.2") * mad, Decimal("0.2") * center)
        for key, quote in list(selected.items()):
            if abs(quote - center) > cutoff:
                exclusions[key] = "Price outlier"
                del selected[key]
    return selected, exclusions


def price_advice(
    price: float, cost: float, margin: float, max_change: float, offers: list[dict],
    fee: float = 0, shipping: float = 0, gst: float = 0,
) -> dict:
    """Evaluate a snapshot. Margin and max_change are percentages, e.g. 20 and 10.

    Each offer needs an ID, store, price, in_stock flag, match decision and score.
    The score ranks duplicates only. The decision selects eligible matches.
    The interval describes the middle half of observed prices.
    """
    price = _number(price, "Price")
    cost = _number(cost, "Cost")
    margin = _number(margin, "Margin")
    max_change = _number(max_change, "Maximum change")
    fee = _number(fee, "Marketplace fee")
    shipping = _number(shipping, "Shipping")
    gst = _number(gst, "GST")
    if price <= 0 or cost < 0 or price != _money(price):
        raise ValueError("Use a positive price in whole cents and a nonnegative cost")
    if not 0 <= margin < 100 or not 0 <= max_change <= 100:
        raise ValueError("Margin must be in [0, 100) and maximum change in [0, 100]")
    if not 0 <= fee < 100 or shipping < 0 or not 0 <= gst <= 100:
        raise ValueError("Fee, shipping or GST is outside its allowed range")

    retention = 1 - gst / (100 + gst) - fee / 100
    minimum_fraction = retention - margin / 100
    if minimum_fraction <= 0:
        raise ValueError("These fees, GST and margin leave no feasible minimum price")
    floor = _money((cost + shipping) / minimum_fraction, ROUND_CEILING)
    delta = price * max_change / 100
    lower = max(CENT, _money(price - delta, ROUND_CEILING))
    upper = _money(price + delta, ROUND_FLOOR)
    selected, exclusions = _select_offers(offers)
    quotes = list(selected.values())
    center = median(quotes) if quotes else None
    interval = None
    if len(quotes) >= 2:
        q1, _, q3 = quantiles(quotes, n=4, method="inclusive")
        interval = [float(_money(q1)), float(_money(q3))]

    result = {
        "market_price": float(_money(center)) if center is not None else None,
        "floor": float(floor),
        "change_bounds": [float(lower), float(upper)],
        "interval": interval,
        "used_ids": list(selected),
        "exclusions": exclusions,
        "action": "review",
        "suggested_price": None,
        "projected_margin": None,
    }
    if floor > upper:
        return {
            **result,
            "reason": "infeasible",
            "explanation": (
                f"Your minimum price is {floor:,.2f}, above your "
                f"{max_change:g}% change limit of {upper:,.2f}."
            ),
        }
    if len(quotes) < MIN_STORES:
        return {
            **result,
            "reason": "thin_market",
            "explanation": f"Need at least {MIN_STORES} comparable stores. Found {len(quotes)} after filtering.",
        }
    if q3 - q1 > MAX_RELATIVE_IQR * center:
        return {
            **result,
            "reason": "wide_spread",
            "explanation": "Store prices vary widely. Verify the product variants and offer terms.",
        }

    target = _money(center)
    if abs(price - center) <= center * HOLD_BAND and price >= floor:
        target = price
        reason = "near_market"
        explanation = (
            "Your price is within 1% of the market median and meets the margin floor."
        )
    elif floor > target and floor >= lower:
        target = floor
        reason = "margin_floor"
        explanation = (
            "The market median is below the minimum price for your target margin."
        )
    elif not lower <= target <= upper:
        target = min(max(target, lower), upper)
        reason = "change_limit"
        explanation = "The price change limit caps the move toward the market median."
    else:
        reason = "market_median"
        explanation = (
            f"The median across {len(quotes)} stores meets both pricing limits."
        )

    return {
        **result,
        "action": "raise" if target > price else "lower" if target < price else "hold",
        "reason": reason,
        "explanation": explanation,
        "suggested_price": float(target),
        "projected_margin": float(_money((target * retention - shipping - cost) * 100 / target)),
        "estimated_profit": float(_money(target * retention - shipping - cost)),
    }
