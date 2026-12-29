"""Parse ShelfSignal's paired and unpaired CSVs, keeping offer IDs stable across price changes."""

import csv
from hashlib import sha256
from io import StringIO
import re


PRODUCT_COLUMNS = ("sku", "title", "price", "cost", "currency")
_OFFER_COLUMNS = ("store", "offer_title", "offer_price", "in_stock")
LISTING_COLUMNS = (*_OFFER_COLUMNS, "currency")
COLUMNS = PRODUCT_COLUMNS + _OFFER_COLUMNS
MAX_PRODUCTS = 50
MAX_OFFERS = 500
_CURRENCIES = {"USD", "INR", "GBP", "EUR"}
_STOCK = {"true": True, "yes": True, "1": True, "false": False, "no": False, "0": False}
_SKU = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
_MONEY = re.compile(r"[0-9]{1,10}(?:\.[0-9]{1,2})?")


def safe_csv_cell(value):
    """Protect spreadsheet text cells. Pass the resulting values to csv.writer."""
    if not isinstance(value, str):
        return value
    leading = value.lstrip().lstrip("\ufeff").lstrip()
    if value.startswith(("\t", "\r", "\n")) or leading.startswith(
        ("=", "+", "-", "@", "＝", "＋", "－", "＠")
    ):
        return "'" + value
    return value


def _amount(row, field, line):
    value = row[field]
    if not _MONEY.fullmatch(value):
        raise ValueError(f"Line {line}: {field} needs a plain decimal like 129.99.")
    number = float(value)
    minimum = 0 if field == "cost" else 0.01
    if not minimum <= number <= 1_000_000_000:
        raise ValueError(
            f"Line {line}: {field} must be between {minimum} and 1000000000."
        )
    return number


def _name(row, field, line, limit=240):
    text = " ".join(row[field].split())
    if not text or len(text) > limit or not text.isprintable():
        raise ValueError(
            f"Line {line}: {field} needs 1 to {limit} printable characters."
        )
    return text


def _rows(text, columns, kind, limit, currency=None):
    """Read a single CSV and normalize its currency before parsing any amounts."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"Choose a CSV file with a header and at least one {kind}.")
    reader = csv.reader(StringIO(text.removeprefix("\ufeff"), newline=""), strict=True)
    count = 0
    try:
        header = [key.strip().lower() for key in next(reader, [])]
        if sorted(header) != sorted(columns):
            raise ValueError("Use each of these columns once: " + ", ".join(columns))

        for cells in reader:
            line = reader.line_num
            if not cells or (len(cells) == 1 and not cells[0].strip()):
                continue
            count += 1
            if count > limit:
                raise ValueError(f"A catalog may contain at most {limit} {kind}s.")
            if len(cells) != len(header):
                raise ValueError(
                    f"Line {line}: expected {len(header)} fields, got {len(cells)}."
                )
            row = dict(zip(header, (cell.strip() for cell in cells)))
            code = row["currency"].upper()
            if code not in _CURRENCIES:
                raise ValueError(f"Line {line}: currency must be USD, INR, GBP or EUR.")
            if currency and code != currency:
                raise ValueError(
                    f"Line {line}: all prices in this file must use {currency}."
                )
            row["currency"] = currency = code
            yield line, row
    except csv.Error as error:
        raise ValueError(
            f"CSV formatting error near line {reader.line_num}: {error}."
        ) from error
    if not count:
        raise ValueError(f"Add at least one {kind} below the header.")


def _product(row, line):
    sku = row["sku"]
    if not _SKU.fullmatch(sku) or re.fullmatch(r"offer-[a-f0-9]{20}", sku):
        raise ValueError(
            f"Line {line}: use a unique SKU starting with a letter or digit, "
            "with up to 64 letters, digits, dots, hyphens or underscores."
        )
    return {
        "id": sku,
        "title": _name(row, "title", line),
        "price": _amount(row, "price", line),
        "cost": _amount(row, "cost", line),
        "currency": row["currency"],
    }


def _listing(row, line):
    stock = row["in_stock"].lower()
    if stock not in _STOCK:
        raise ValueError(f"Line {line}: in_stock must be true/false, yes/no or 1/0.")
    return {
        "title": _name(row, "offer_title", line),
        "price": _amount(row, "offer_price", line),
        "store": _name(row, "store", line, limit=80),
        "in_stock": _STOCK[stock],
    }


def offer_id(sku: str, store: str, title: str) -> str:
    """Keep listing identity stable when stock status, price or row order changes."""
    key = "\0".join((sku, store.casefold(), title.casefold()))
    return "offer-" + sha256(key.encode("utf-8")).hexdigest()[:20]


def parse_catalog(text: str) -> list[dict]:
    """Group rows by SKU, preserving first-seen order. Reject invalid files as a unit."""
    products = {}
    offer_lines = {}
    for line, row in _rows(text, COLUMNS, "offer", MAX_OFFERS):
        product = _product(row, line)
        sku = product["id"]
        if sku in products:
            for field, value in product.items():
                if products[sku][field] != value:
                    raise ValueError(
                        f"Line {line}: inconsistent {field} for SKU {sku}."
                    )
        else:
            products[sku] = {**product, "offers": []}

        listing = _listing(row, line)
        key = offer_id(sku, listing["store"], listing["title"])
        if key in offer_lines:
            first = offer_lines[key]
            raise ValueError(
                f"Line {line}: duplicate listing for {sku} from line {first}."
            )
        offer_lines[key] = line
        products[sku]["offers"].append({"id": key, **listing})
    return list(products.values())


def parse_sources(
    products_csv: str, listings_csv: str
) -> tuple[list[dict], list[dict]]:
    """Load unpaired merchant products and competitor listings in one currency."""
    products = {}
    try:
        for line, row in _rows(products_csv, PRODUCT_COLUMNS, "product", MAX_PRODUCTS):
            product = _product(row, line)
            sku = product["id"]
            if sku in products:
                raise ValueError(f"Line {line}: duplicate SKU {sku}.")
            products[sku] = {**product, "offers": []}
    except ValueError as error:
        raise ValueError(f"Products CSV: {error}") from error

    currency = next(iter(products.values()))["currency"]
    listings = []
    listing_lines = {}
    try:
        for line, row in _rows(
            listings_csv, LISTING_COLUMNS, "listing", MAX_OFFERS, currency
        ):
            listing = _listing(row, line)
            key = (listing["store"].casefold(), listing["title"].casefold())
            if key in listing_lines:
                first = listing_lines[key]
                raise ValueError(f"Line {line}: duplicate listing from line {first}.")
            listing_lines[key] = line
            listings.append(listing)
    except ValueError as error:
        raise ValueError(f"Listings CSV: {error}") from error
    return list(products.values()), listings
