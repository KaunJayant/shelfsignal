"""Read an individual product page over verified HTTPS without executing scripts."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from http.client import HTTPException, HTTPSConnection
from ipaddress import ip_address, ip_network
import json
import re
import socket
import ssl
from threading import BoundedSemaphore
from time import monotonic
from urllib.parse import quote, urljoin, urlsplit

MAX_BYTES = 1_048_576
MAX_REDIRECTS = 3
TIMEOUT = 12
_POOL = ThreadPoolExecutor(max_workers=6, thread_name_prefix="product-fetch")
_SLOTS = BoundedSemaphore(6)
_TRANSITION_NETS = tuple(
    map(ip_network, ("64:ff9b::/96", "64:ff9b:1::/48", "2002::/16", "2001::/32"))
)
_HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}")


def _target(url):
    if (
        not isinstance(url, str)
        or len(url) > 2048
        or any(char == "\\" or not char.isprintable() or char.isspace() for char in url)
    ):
        raise ValueError("Enter a product URL without spaces or control characters.")
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if (
        parsed.scheme != "https"
        or not _HOST.fullmatch(host)
        or len(host) > 253
        or parsed.netloc.lower() not in (host, host + ":443")
        or host.endswith((".localhost", ".local", ".internal"))
    ):
        raise ValueError("Use a public HTTPS domain on port 443 without login details.")
    target = quote(parsed.path or "/", safe="/%:@!$&'()*+,;=-._~")
    if parsed.query:
        target += "?" + quote(parsed.query, safe="/%:@!$&'()*+,;=-._~?")
    return host, target


def _resolve(host):
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not addresses:
        raise ValueError("Could not resolve the store domain.")
    for _, _, _, _, address in addresses:
        ip = ip_address(address[0])
        if (
            not ip.is_global
            or ip.is_multicast
            or ip.is_reserved
            or getattr(ip, "ipv4_mapped", None) is not None
            or any(ip in network for network in _TRANSITION_NETS)
        ):
            raise ValueError("This domain resolved to a restricted network address.")
    return addresses


class _PinnedHTTPS(HTTPSConnection):
    """Dial the vetted numeric address while retaining the host for TLS and HTTP."""

    def connect(self):
        addresses = _resolve(self.host)
        for family, kind, protocol, _, address in addresses:
            raw = socket.socket(family, kind, protocol)
            try:
                raw.settimeout(self.timeout)
                raw.connect(address)
            except OSError:
                raw.close()
                continue
            try:
                self.sock = ssl.create_default_context().wrap_socket(
                    raw, server_hostname=self.host
                )
            except Exception:
                raw.close()
                raise
            return
        raise ValueError("Could not connect to the store.")


def _read_html(response, deadline):
    if response.headers.get_content_type() not in (
        "text/html",
        "application/xhtml+xml",
    ):
        raise ValueError("The store did not return an HTML product page.")
    if response.getheader("Content-Encoding", "identity").lower() != "identity":
        raise ValueError("The store sent an unsupported compressed response.")
    if int(response.getheader("Content-Length", "0")) > MAX_BYTES:
        raise ValueError("The page exceeds the 1 MiB limit.")
    body = bytearray()
    while len(body) <= MAX_BYTES:
        if monotonic() >= deadline:
            raise TimeoutError()
        chunk = response.read1(min(65536, MAX_BYTES + 1 - len(body)))
        if not chunk:
            charset = response.headers.get_content_charset() or "utf-8"
            if charset not in (
                "utf-8",
                "utf8",
                "iso-8859-1",
                "windows-1252",
                "us-ascii",
            ):
                raise ValueError("Unsupported page encoding.")
            return body.decode(charset, errors="replace")
        body.extend(chunk)
    raise ValueError("The page exceeds the 1 MiB limit.")


def _download(url):
    deadline = monotonic() + TIMEOUT
    for _ in range(MAX_REDIRECTS + 1):
        host, path = _target(url)
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError()
        connection = _PinnedHTTPS(host, timeout=min(5, remaining))
        try:
            connection.request(
                "GET",
                path,
                headers={
                    "User-Agent": "ShelfSignal/1.0",
                    "Accept": "text/html, application/xhtml+xml",
                    "Accept-Encoding": "identity",
                    "Connection": "close",
                },
            )
            with connection.getresponse() as response:
                if response.status in (301, 302, 303, 307, 308):
                    location = response.getheader("Location")
                    if not location:
                        raise ValueError("The store returned an incomplete redirect.")
                    url = urljoin(url, location)
                    continue
                if response.status != 200:
                    raise ValueError(f"The store returned HTTP {response.status}.")
                return _extract(_read_html(response, deadline), url)
        finally:
            connection.close()
    raise ValueError("Too many redirects from the store.")


def fetch_product(url: str) -> dict:
    """Return the title, price, currency, availability and final URL of one offer."""
    _target(url)
    # The outer timeout also covers DNS lookup and a peer trickling response headers.
    # Keep the slot occupied until the underlying work actually finishes.
    if not _SLOTS.acquire(blocking=False):
        raise ValueError("Too many active store requests. Try again shortly.")
    try:
        pending = _POOL.submit(_download, url)
    except RuntimeError:
        _SLOTS.release()
        raise ValueError("The fetch service is shutting down.") from None
    pending.add_done_callback(lambda _: _SLOTS.release())
    try:
        return pending.result(timeout=TIMEOUT)
    except TimeoutError:
        raise ValueError("The store took too long to respond.") from None
    except (OSError, HTTPException):
        raise ValueError("Could not read the page over verified HTTPS.") from None


class _ProductPage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta = {}
        self.documents = []
        self.capture = {}

    def handle_starttag(self, tag, attrs):
        fields = {k: v or "" for k, v in attrs}
        if tag == "meta":
            key = fields.get("property") or fields.get("name") or fields.get("itemprop")
            if key:
                self.meta[key.lower()] = fields.get("content", "").strip()
        elif (
            tag == "script"
            and fields.get("type", "").split(";")[0].strip().lower()
            == "application/ld+json"
        ):
            self.capture[tag] = ("json", [])
        elif tag in ("h1", "title"):
            self.capture[tag] = (tag, [])
        elif tag == "p":
            for key in ("price_color", "availability"):
                if key in fields.get("class", "").split():
                    self.capture[tag] = (key, [])

    def handle_data(self, data):
        for _, chunks in self.capture.values():
            chunks.append(data)

    def handle_endtag(self, tag):
        if tag not in self.capture:
            return
        key, chunks = self.capture.pop(tag)
        content = "".join(chunks).strip()
        if key == "json":
            try:
                self.documents.append(json.loads(content))
            except (ValueError, RecursionError):
                pass
        else:
            self.meta.setdefault(key, content)


def _products(documents):
    pending = list(documents)
    while pending:
        item = pending.pop()
        if isinstance(item, list):
            pending.extend(item)
        elif isinstance(item, dict):
            types = item.get("@type", [])
            if isinstance(types, str):
                types = [types]
            if isinstance(types, list) and any(
                str(t).rsplit("/", 1)[-1] == "Product" for t in types
            ):
                yield item
            for key in ("@graph", "mainEntity"):
                if key in item:
                    pending.append(item[key])


def _stock(value):
    key = re.sub(r"[^a-z]", "", str(value).lower().rsplit("/", 1)[-1])
    if key in ("instock", "available", "limitedavailability", "onlineonly"):
        return True
    if key in (
        "outofstock",
        "soldout",
        "discontinued",
        "backorder",
        "preorder",
        "unavailable",
    ):
        return False
    return None


def _extract(html, url):
    page = _ProductPage()
    page.feed(html)
    page.close()
    meta = page.meta
    products = list(_products(page.documents))
    if len(products) > 1:
        raise ValueError("Multiple products found. Choose a single product page.")
    product = products[0] if products else {}
    offer = product.get("offers", {})
    if isinstance(offer, list):
        if len(offer) != 1:
            raise ValueError("Choose a single product variant with one offer.")
        offer = offer[0]
    if not isinstance(offer, dict):
        raise ValueError("Missing structured offer details.")
    title = (
        product.get("name")
        or meta.get("og:title")
        or meta.get("h1")
        or meta.get("title")
    )
    if not isinstance(title, str) or not title.strip():
        raise ValueError("The page has no readable product title.")
    title = " ".join(title.split())
    if len(title) > 240 or not title.isprintable():
        raise ValueError("The product title needs up to 240 printable characters.")
    amount = offer.get(
        "price",
        meta.get("product:price:amount")
        or meta.get("og:price:amount")
        or meta.get("price"),
    )
    code = (
        offer.get("priceCurrency")
        or meta.get("product:price:currency")
        or meta.get("og:price:currency")
        or meta.get("pricecurrency")
    )
    availability = (
        offer.get("availability")
        or meta.get("product:availability")
        or meta.get("availability")
    )
    if urlsplit(url).hostname == "books.toscrape.com" and re.fullmatch(
        r"/catalogue/[^/]+_\d+/(?:index\.html)?", urlsplit(url).path
    ):
        match = re.fullmatch(r"£([0-9]+\.[0-9]{2})", meta.get("price_color", ""))
        if match:
            amount, code = match.group(1), "GBP"
            availability = str(availability).split("(")[0]
    currency = str(code).strip().upper()
    if currency not in {"USD", "INR", "GBP", "EUR"}:
        raise ValueError("Expected an explicit USD, INR, GBP or EUR price.")
    try:
        price = Decimal(str(amount))
        if (
            not price.is_finite()
            or not 0 < price <= 1_000_000_000
            or price.quantize(Decimal("0.01")) != price
        ):
            raise InvalidOperation
    except InvalidOperation:
        raise ValueError(
            "The page needs one positive price in major currency units."
        ) from None
    return {
        "title": title,
        "price": float(price),
        "currency": currency,
        "in_stock": _stock(availability),
        "url": url,
    }
