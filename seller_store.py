"""Local seller product snapshots and fresh tracked-link action list."""
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from monitor import DB as WATCH_DB, database as watch_database

router = APIRouter(prefix='/api/seller')
DB = Path(__file__).parent / '.local' / 'products.db'

@contextmanager
def connection():
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute('CREATE TABLE IF NOT EXISTS products (id INTEGER PRIMARY KEY, data TEXT NOT NULL, updated INTEGER NOT NULL)')
    try:
        with db:
            yield db
    finally:
        db.close()

class Saved(BaseModel):
    data: dict

@router.get('/products')
def products():
    with connection() as db:
        rows=db.execute('SELECT id,data,updated FROM products ORDER BY updated DESC').fetchall()
    return [{'id':r['id'],'data':json.loads(r['data']),'updated':r['updated']} for r in rows]

@router.post('/products')
def add(item: Saved):
    if not item.data.get('title'): raise HTTPException(422,'Product name is required')
    with connection() as db:
        row=db.execute('INSERT INTO products(data,updated) VALUES (?,?)',(json.dumps(item.data),int(time.time())))
        return {'id':row.lastrowid}

@router.put('/products/{id}')
def edit(id:int,item:Saved):
    if not item.data.get('title'): raise HTTPException(422,'Product name is required')
    with connection() as db:
        result=db.execute('UPDATE products SET data=?,updated=? WHERE id=?',(json.dumps(item.data),int(time.time()),id))
        if not result.rowcount: raise HTTPException(404,'Product not found')
    return {'id':id}

@router.delete('/products/{id}')
def delete(id:int):
    with connection() as db:
        result=db.execute('DELETE FROM products WHERE id=?',(id,))
        if not result.rowcount: raise HTTPException(404,'Product not found')
    return {'ok':True}

@router.get('/actions')
def actions():
    from app import SellerRequest, seller_analyze
    def money(value, currency):
        symbols = {'INR': '₹', 'USD': '$', 'GBP': '£', 'EUR': '€'}
        raw = f'{abs(value):.2f}'
        whole, fraction = raw.split('.')
        if currency == 'INR' and len(whole) > 3:
            tail, head = whole[-3:], whole[:-3]
            groups = []
            while head:
                groups.insert(0, head[-2:])
                head = head[:-2]
            whole = ','.join([*groups, tail])
        else:
            whole = f'{int(whole):,}'
        return f'{symbols.get(currency, currency + " ")}{whole}.{fraction}'

    result=[]
    with watch_database() as db:
        watches={r['url']:dict(r) for r in db.execute('SELECT * FROM watches')}
        for item in products():
            data=item['data']
            current_offers=[]
            checked=[]
            for offer in data.get('offers',[]):
                watch=watches.get(offer.get('url'))
                if not watch or not watch['active'] or watch['error'] or watch['due'] < time.time(): continue
                observation=db.execute('SELECT ts,payload FROM observations WHERE wid=? ORDER BY ts DESC LIMIT 1',(watch['id'],)).fetchone()
                if not observation: continue
                current=json.loads(observation['payload'])
                if current.get('currency')!=data.get('currency') or current.get('title')!=offer.get('title'): continue
                current_offers.append({**offer,'price':current['price'],'in_stock':current['in_stock']})
                checked.append(observation['ts'])
            use_current = len(current_offers) >= 3
            offers = current_offers if use_current else data.get('offers', [])
            summary={'id':item['id'],'title':data.get('title'),
                     'currency':data.get('currency'), 'saved_at':item['updated'],
                     'last_checked':min(checked) if use_current else None,
                     'basis':'fresh tracked prices' if use_current else 'based on saved prices',
                     'message':'No usable saved offers'}
            if offers:
                try:
                    advice=seller_analyze(SellerRequest(**{**data,'offers':offers}))['advice']
                    if advice['suggested_price'] is None:
                        summary['message']=advice['explanation']
                    else:
                        difference=round(advice['suggested_price']-data['price'],2)
                        if difference > 0:
                            summary['message']='You can raise by '+money(difference,data['currency'])
                        elif difference < 0:
                            summary['message']='You can lower by '+money(difference,data['currency'])
                        else:
                            summary['message']='Keep your current price'
                        used = [offer for index,offer in enumerate(offers) if str(index) in advice['used_ids']]
                        if used and data['price'] > max(offer['price'] for offer in used):
                            summary['message']='You are the most expensive. '+summary['message']
                except (ValueError,KeyError,TypeError):
                    summary['message']='Check saved product details and prices'
            result.append(summary)
    return result
