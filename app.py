"""ShelfSignal local API. Requests are independent, including manual decisions."""

from collections import Counter
import csv
import io
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, ConfigDict, Field

from catalog import offer_id, parse_catalog, parse_sources, safe_csv_cell
from matcher import compare
from matcher.weblink import compare_web
from matcher.features import parse, conflict
from matcher.baseline import is_likely_match
from matcher.retrieval import retrieve
from matcher.transformer import compare_transformer
from monitor import lifespan, router
from pricing import price_advice
from seller_store import router as seller_router
from live_fetch import fetch_product
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
SAMPLE = ROOT / "examples" / "catalog.csv"
PUBLIC_DEMO = os.getenv("PUBLIC_DEMO") == "1"

@asynccontextmanager
async def demo_lifespan(app):
    yield

app = FastAPI(title="ShelfSignal", version="2.0.0", lifespan=demo_lifespan if PUBLIC_DEMO else lifespan,
              docs_url=None if PUBLIC_DEMO else "/docs", redoc_url=None if PUBLIC_DEMO else "/redoc",
              openapi_url=None if PUBLIC_DEMO else "/openapi.json")
allowed_hosts = ["127.0.0.1", "localhost", "testserver"]
external_host = os.getenv("RENDER_EXTERNAL_HOSTNAME", "").strip().lower()
if external_host and external_host != "*" and all(c.isalnum() or c in ".-" for c in external_host):
    allowed_hosts.append(external_host)
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=allowed_hosts
)
app.include_router(router)
app.include_router(seller_router)


@app.middleware("http")
async def demo_restrictions(request, call_next):
    if PUBLIC_DEMO:
        path = request.url.path
        allowed = {"/api/seller/analyze", "/api/seller/csv", "/api/seller/sample"}
        if (path.startswith("/api/") and path not in allowed) or path in {"/example.csv", "/examples/products.csv", "/examples/listings.csv"}:
            return JSONResponse({"detail": "Not available in the public demo."}, status_code=404)
        if request.method in {"POST", "PUT", "PATCH"}:
            total = 0
            chunks = []
            async for chunk in request.stream():
                total += len(chunk)
                if total > 131072:
                    return JSONResponse({"detail": "Request too large."}, status_code=413)
                chunks.append(chunk)
            body = b"".join(chunks)
            request._body = body
    return await call_next(request)


@app.get("/config.js", include_in_schema=False)
def frontend_config():
    return Response(f"window.SHELFSIGNAL_DEMO = {'true' if PUBLIC_DEMO else 'false'};", media_type="application/javascript", headers={"Cache-Control": "no-store"})


class Sources(BaseModel):
    model_config = ConfigDict(extra="forbid")
    products: str = Field(max_length=1_000_000)
    listings: str = Field(max_length=1_000_000)


class Analysis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: Literal["logistic", "transformer", "web", "weblink"] = "logistic"
    catalog: str | None = Field(None, max_length=1_000_000)
    sources: Sources | None = None
    margin: float = Field(25, ge=0, le=95)
    max_change: float = Field(10, ge=0, le=100)
    overrides: dict[str, Literal["match", "reject"]] = Field(
        default_factory=dict, max_length=500
    )


class Pair(BaseModel):
    left: str = Field(min_length=1, max_length=240)
    right: str = Field(min_length=1, max_length=240)


def compare_pair(pair: Pair):
    if not pair.left.strip() or not pair.right.strip():
        raise HTTPException(422, "Enter both product titles.")
    return {
        **compare(pair.left, pair.right),
        "transformer": compare_transformer(pair.left, pair.right),
        "weblink": compare_web(pair.left, pair.right),
        "web": compare_transformer(pair.left, pair.right, True),
        "baseline": is_likely_match(pair.left, pair.right),
    }


class SellerOffer(BaseModel):
    store: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=240)
    price: float = Field(gt=0, le=1_000_000_000, allow_inf_nan=False)
    in_stock: bool | None = True
    confirmed: bool = False
    url: str | None = Field(None, max_length=2048)


class SellerRequest(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    price: float = Field(gt=0, le=1_000_000_000, allow_inf_nan=False)
    cost: float = Field(ge=0, le=1_000_000_000, allow_inf_nan=False)
    currency: Literal["USD", "INR", "GBP", "EUR"]
    margin: float = Field(25, ge=0, lt=100, allow_inf_nan=False)
    max_change: float = Field(10, ge=0, le=100, allow_inf_nan=False)
    fee: float = Field(0, ge=0, lt=100, allow_inf_nan=False)
    shipping: float = Field(0, ge=0, le=1_000_000_000, allow_inf_nan=False)
    gst: float = Field(0, ge=0, le=100, allow_inf_nan=False)
    offers: list[SellerOffer] = Field(max_length=500)


class OfferURL(BaseModel):
    url: str = Field(min_length=10, max_length=2000)


class OfferCSV(BaseModel):
    text: str = Field(min_length=1, max_length=1_000_000)
    currency: Literal["USD", "INR", "GBP", "EUR"]


@app.post("/api/seller/link")
def seller_link(item: OfferURL):
    try:
        found = fetch_product(item.url)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"store": urlsplit(found["url"]).hostname, **found}


@app.post("/api/seller/csv")
def seller_csv(item: OfferCSV):
    if PUBLIC_DEMO and len(item.text.encode("utf-8")) > 100_000:
        raise HTTPException(413, "CSV is too large for the public demo.")
    product = f"sku,title,price,cost,currency\nitem,Imported item,1,0,{item.currency}\n"
    try:
        _, offers = parse_sources(product, item.text)
        if PUBLIC_DEMO and len(offers) > 50:
            raise ValueError("The public demo supports up to 50 offers.")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"offers": offers}


@app.post("/api/seller/analyze")
def seller_analyze(item: SellerRequest):
    if PUBLIC_DEMO and len(item.offers) > 50:
        raise HTTPException(422, "The public demo supports up to 50 offers.")
    offers = []
    for index, offer in enumerate(item.offers):
        score = compare_web(item.title, offer.title)
        mismatch = conflict(parse(item.title), parse(offer.title))
        offers.append({
            "id": str(index), "store": offer.store.strip(),
            "title": offer.title.strip(), "price": offer.price,
            "in_stock": offer.in_stock, "score": score["score"],
            "model_decision": score["decision"],
            "reason": mismatch,
            "decision": "match" if offer.confirmed else "reject" if score["decision"] == "reject" else "review",
            "url": offer.url,
        })
    return {"offers": offers, "advice": price_advice(
        item.price, item.cost, item.margin, item.max_change, offers,
        item.fee, item.shipping, item.gst,
    )}


@app.get("/api/seller/sample")
def seller_sample():
    sample = parse_catalog(SAMPLE.read_text(encoding="utf-8"))[0]
    return {"title": sample["title"], "price": sample["price"],
            "cost": sample["cost"], "currency": sample["currency"],
            "offers": [{"store": o["store"], "title": o["title"],
                        "price": o["price"], "in_stock": o["in_stock"]}
                       for o in sample["offers"]]}


def discover(sources: Sources):
    products, listings = parse_sources(sources.products, sources.listings)
    candidates = retrieve(
        [p["title"] for p in products], [o["title"] for o in listings]
    )
    for p, neighbors in zip(products, candidates, strict=True):
        for rank, (idx, similarity) in enumerate(neighbors, start=1):
            listing = listings[idx]
            p["offers"].append(
                {
                    **listing,
                    "id": offer_id(p["id"], listing["store"], listing["title"]),
                    "source_index": idx,
                    "retrieval_rank": rank,
                    "similarity": round(similarity, 6),
                }
            )
    return products


def analyze(request: Analysis):
    sample = request.catalog is None and request.sources is None
    try:
        if request.sources:
            if request.catalog is not None:
                raise ValueError(
                    "Choose either two separate files or a paired catalog."
                )
            products = discover(request.sources)
        else:
            products = parse_catalog(
                SAMPLE.read_text(encoding="utf-8") if sample else request.catalog
            )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    ids = {offer["id"] for p in products for offer in p["offers"]}
    if request.overrides.keys() - ids:
        raise HTTPException(422, "A review refers to a listing outside this catalog.")
    claims = Counter()
    confirmed = set()
    for p in products:
        for offer in p["offers"]:
            result = compare(p["title"], offer["title"])
            if request.model == "weblink":
                result.update(compare_web(p["title"], offer["title"]))
                result["reasons"].insert(
                    0,
                    "Web Link compares title fragments, model identifiers and specifications",
                )
            elif request.model != "logistic":
                result.update(
                    compare_transformer(
                        p["title"], offer["title"], request.model == "web"
                    )
                )
            offer.update(result)
            offer["original"] = result["decision"]
            offer["decision"] = request.overrides.get(offer["id"], result["decision"])
            offer["manual"] = offer["id"] in request.overrides
            if (
                request.model in {"web", "weblink"}
                and not offer["manual"]
                and result["decision"] == "match"
            ):
                offer["decision"] = "review"
                offer["reasons"].append("Experimental web model requires confirmation")
            if request.sources and offer["decision"] == "match":
                index = offer["source_index"]
                claims[index] += 1
                if offer["manual"]:
                    if index in confirmed:
                        raise HTTPException(
                            422, "This listing is already confirmed for another SKU."
                        )
                    confirmed.add(index)

    for p in products:
        for offer in p["offers"]:
            if (
                request.sources
                and offer["decision"] == "match"
                and not offer["manual"]
                and claims[offer["source_index"]] > 1
            ):
                offer["decision"] = "review"
                offer["reasons"].append("Another SKU also matches this listing")
        p["advice"] = price_advice(
            p["price"], p["cost"], request.margin, request.max_change, p["offers"]
        )
    return {
        "products": products,
        "sample": sample,
        "discovery": request.sources is not None,
    }


@app.post("/api/analyze")
def run_analysis(request: Analysis):
    return analyze(request)


@app.post("/api/export")
def export(request: Analysis):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(
        [
            "sku",
            "title",
            "currency",
            "current_price",
            "cost",
            "minimum_margin_pct",
            "max_change_pct",
            "price_floor",
            "market_median",
            "suggested_price",
            "projected_margin_pct",
            "action",
            "rationale",
            "store",
            "offer_title",
            "offer_price",
            "in_stock",
            "score",
            "model_decision",
            "final_decision",
            "manual_review",
            "used",
            "exclusion",
            "evidence",
            "retrieval_rank",
            "retrieval_cosine",
            "matcher",
        ]
    )
    for product in analyze(request)["products"]:
        a = product["advice"]
        for offer in product["offers"]:
            row = [
                product["id"],
                product["title"],
                product["currency"],
                product["price"],
                product["cost"],
                request.margin,
                request.max_change,
                a["floor"],
                a["market_price"],
                a["suggested_price"],
                a["projected_margin"],
                a["action"],
                a["explanation"],
                offer["store"],
                offer["title"],
                offer["price"],
                offer["in_stock"],
                offer["score"],
                offer["original"],
                offer["decision"],
                offer["manual"],
                offer["id"] in a["used_ids"],
                a["exclusions"].get(offer["id"]),
                " · ".join(offer["reasons"]),
                offer.get("retrieval_rank"),
                offer.get("similarity"),
                request.model,
            ]
            writer.writerow([safe_csv_cell(v) for v in row])
    return Response(
        stream.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=shelfsignal.csv"},
    )


@app.get("/api/benchmark")
def benchmark():
    def read(name):
        return json.loads((ROOT / name).read_text(encoding="utf8"))

    return {
        **read("matcher/metrics.json"),
        "transformer": read("matcher/transformer_metrics.json"),
        "external": read("external_metrics.json"),
        "web": read("matcher/web_metrics.json"),
        "weblink": read("matcher/weblink_metrics.json"),
        "web_audit": read("matcher/web_audit.json"),
    }


@app.get("/example.csv")
def example():
    return FileResponse(SAMPLE, filename="catalog.csv")


@app.get("/examples/{name}")
def source_example(name: Literal["products.csv", "listings.csv"]):
    return FileResponse(SAMPLE.parent / name, filename=name)


app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="web")

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0" if PUBLIC_DEMO else "127.0.0.1", port=int(os.getenv("PORT", "8765")) if PUBLIC_DEMO else 8765,
                proxy_headers=PUBLIC_DEMO, forwarded_allow_ips="127.0.0.1" if PUBLIC_DEMO else "")
