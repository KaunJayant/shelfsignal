"""Local, single-worker scheduler. Each listing has an independent history."""

import csv
import io
import json
import sqlite3
import threading
import time
from contextlib import contextmanager, asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from live_fetch import fetch_product

DB = Path(__file__).parent / ".local" / "watch.db"
lock = threading.Lock()


@contextmanager
def database():
    DB.parent.mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS watches(id INTEGER PRIMARY KEY AUTOINCREMENT,url TEXT UNIQUE, cadence INTEGER,due INTEGER,active INTEGER,error TEXT)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS observations(wid INTEGER,ts INTEGER,payload TEXT, PRIMARY KEY(wid,ts))"
            )
            yield db
    finally:
        db.close()


def now():
    return int(time.time())


def save(db, wid, item, ts):
    db.execute(
        "INSERT OR REPLACE INTO observations VALUES(?,?,?)", (wid, ts, json.dumps(item))
    )
    db.execute(
        "DELETE FROM observations WHERE wid=? AND ts NOT IN (SELECT ts FROM observations WHERE wid=? ORDER BY ts DESC LIMIT 365)",
        (wid, wid),
    )


def read(db, wid):
    return [
        dict(json.loads(r["payload"]), timestamp=r["ts"])
        for r in db.execute(
            "SELECT * FROM observations WHERE wid=? ORDER BY ts", (wid,)
        )
    ]


def check(wid):
    with lock:
        with database() as db:
            watch = db.execute("SELECT * FROM watches WHERE id=?", (wid,)).fetchone()
            if not watch or not watch["active"] or watch["due"] > now():
                return
            previous = read(db, wid)[-1]
        try:
            item = fetch_product(watch["url"])
            if (
                item["currency"] != previous["currency"]
                or item["title"].casefold() != previous["title"].casefold()
            ):
                raise ValueError(
                    "Product title or currency changed. Verify the listing and start a new watch."
                )
            error = None
        except ValueError as exc:
            error = str(exc)
        except Exception:
            error = "Fetch failed. Check this URL."
        with database() as db:
            if (
                db.execute(
                    "UPDATE watches SET error=?,due=? WHERE id=? AND active=1",
                    (error, now() + watch["cadence"], wid),
                ).rowcount
                and not error
            ):
                save(db, wid, item, now())


def tick():
    with database() as db:
        due = db.execute(
            "SELECT id FROM watches WHERE active=1 AND due<=? ORDER BY due LIMIT 1",
            (now(),),
        ).fetchone()
    if due:
        check(due[0])


def run(stop):
    while not stop.wait(10):
        try:
            tick()
        except sqlite3.Error:
            import logging

            logging.exception("Watch database unavailable")


@asynccontextmanager
async def lifespan(app):
    stop = threading.Event()
    worker = threading.Thread(target=run, args=(stop,), daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()


router = APIRouter(prefix="/api")


class Watch(BaseModel):
    url: str = Field(min_length=10, max_length=2000)
    hours: int = Field(default=24, ge=1, le=168)


def guard(request):
    if request.headers.get("origin", str(request.base_url).rstrip("/")) != str(
        request.base_url
    ).rstrip("/"):
        raise HTTPException(403, "Use the local dashboard.")


@router.post("/watch")
def add(watch: Watch, request: Request):
    guard(request)
    url = watch.url.strip()
    with lock:
        with database() as db:
            if db.execute("SELECT COUNT(*) FROM watches").fetchone()[0] >= 30:
                raise HTTPException(422, "Limit of 30 watches.")
            if db.execute("SELECT 1 FROM watches WHERE url=?", (url,)).fetchone():
                raise HTTPException(422, "Already watching this URL.")
        try:
            item = fetch_product(url)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        ts = now()
        with database() as db:
            wid = db.execute(
                "INSERT INTO watches(url,cadence,due,active) VALUES(?,?,?,1)",
                (url, watch.hours * 3600, ts + watch.hours * 3600),
            ).lastrowid
            save(db, wid, item, ts)
    return {"id": wid}


@router.get("/watch")
def watches():
    results = []
    with database() as db:
        for row in db.execute("SELECT * FROM watches ORDER BY id DESC"):
            history = read(db, row["id"])
            latest = history[-1]
            changes = []
            for a, b in zip(history, history[1:]):
                if a["price"] != b["price"] or a["in_stock"] != b["in_stock"]:
                    changes.append(
                        dict(
                            timestamp=b["timestamp"],
                            before=a["price"],
                            after=b["price"],
                            stock=b["in_stock"],
                            was=a["in_stock"],
                        )
                    )
            results.append(
                {
                    **dict(row),
                    "latest": latest,
                    "changes": changes[-5:],
                    "history": [[h["timestamp"], h["price"]] for h in history],
                }
            )
    return results


@router.post("/watch/{wid}/{action}")
def control(wid: int, action: str, request: Request):
    guard(request)
    with database() as db:
        if action == "remove":
            db.execute("DELETE FROM observations WHERE wid=?", (wid,))
            db.execute("DELETE FROM watches WHERE id=?", (wid,))
        elif action in ("pause", "resume"):
            db.execute(
                "UPDATE watches SET active=? WHERE id=?", (action == "resume", wid)
            )
        else:
            raise HTTPException(422, "Unknown watch command.")
    return {"ok": True}


class Basket(BaseModel):
    merchant: int
    cost: float = Field(ge=0, le=1000000000, allow_inf_nan=False)


@router.post("/basket")
def basket(basket: Basket):
    with database() as db:
        rows = {
            w["id"]: read(db, w["id"])[-1]
            for w in db.execute(
                "SELECT * FROM watches WHERE active=1 AND error IS NULL AND due>=?",
                (now(),),
            )
        }
    if basket.merchant not in rows:
        raise HTTPException(422, "Choose an active, current listing without errors.")
    own = rows.pop(basket.merchant)
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(
        "sku,title,price,cost,currency,store,offer_title,offer_price,in_stock".split(
            ","
        )
    )
    seen = set()
    for o in rows.values():
        store = urlsplit(o["url"]).hostname.removeprefix("www.")
        key = store, o["title"].casefold()
        if (
            o["currency"] != own["currency"]
            or store == urlsplit(own["url"]).hostname.removeprefix("www.")
            or key in seen
        ):
            continue
        seen.add(key)
        writer.writerow(
            [
                f"LIVE-{basket.merchant}",
                own["title"],
                own["price"],
                basket.cost,
                own["currency"],
                store,
                o["title"],
                o["price"],
                o["in_stock"] is True,
            ]
        )
    if not seen:
        raise HTTPException(
            422, "Add a current listing from another store in the same currency first."
        )
    return {"catalog": stream.getvalue(), "model": "weblink"}
