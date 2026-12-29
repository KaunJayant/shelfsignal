from unittest import TestCase
from unittest.mock import patch
from fastapi.testclient import TestClient
from app import app
from pricing import price_advice
import tempfile
from pathlib import Path
from unittest.mock import patch
import seller_store

class SellerFlowTests(TestCase):
    def setUp(self):
        self.client=TestClient(app)
        self.addCleanup(self.client.close)
        self.offer={"store":"Other store","title":"Sony WH-1000XM5","price":300,"in_stock":True}
        self.base={"title":"Sony WH-1000XM5","price":350,"cost":200,"currency":"USD","offers":[dict(self.offer,store=s) for s in ('A','B','C')]}

    def test_unconfirmed_never_sets_price(self):
        result=self.client.post('/api/seller/analyze',json=self.base)
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.json()['advice']['used_ids'],[])
        self.assertIsNone(result.json()['advice']['suggested_price'])
        self.assertTrue(all(x['model_decision'] for x in result.json()['offers']))
        for offer in self.base['offers']: offer['confirmed']=True
        result=self.client.post('/api/seller/analyze',json=self.base).json()
        self.assertEqual(len(result['advice']['used_ids']),3)
        self.assertIsNotNone(result['advice']['suggested_price'])

    def test_currency_and_csv_validation(self):
        payload={**self.base,'currency':'JPY'}
        self.assertEqual(self.client.post('/api/seller/analyze',json=payload).status_code,422)
        text='store,offer_title,offer_price,in_stock,currency\nShop,Sony WH-1000XM5,300,true,USD\n'
        result=self.client.post('/api/seller/csv',json={'text':text,'currency':'USD'})
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.json()['offers'][0]['price'],300)
        self.assertEqual(self.client.post('/api/seller/csv',json={'text':text,'currency':'INR'}).status_code,422)

    def test_link_uses_real_extractor(self):
        with patch('app.fetch_product',return_value={'url':'https://store.example/item','title':'Sony WH-1000XM5','price':300,'currency':'USD','in_stock':True}):
            result=self.client.post('/api/seller/link',json={'url':'https://store.example/item'})
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.json()['store'],'store.example')

    def test_profit_formula_and_floor(self):
        offers=[{'id':str(i),'store':str(i),'price':200,'in_stock':True,'decision':'match','score':1} for i in range(3)]
        result=price_advice(200,100,20,50,offers,fee=10,shipping=10,gst=18)
        # At P=200, GST=30.5085, fee=20, shipping=10, cost=100.
        self.assertEqual(result['floor'],200.93)
        self.assertEqual(result['estimated_profit'],40.19)
        self.assertEqual(result['projected_margin'],20.0)
        zero=price_advice(200,100,20,50,offers)
        self.assertEqual(zero['estimated_profit'],100)

    def test_infeasible_price_explains_actual_limits(self):
        result=price_advice(1000,1105,0,10,[])
        self.assertIsNone(result['suggested_price'])
        self.assertEqual(result['floor'],1105)
        self.assertEqual(result['change_bounds'][1],1100)
        self.assertIn('minimum price is 1,105.00',result['explanation'])
        self.assertIn('10% change limit of 1,100.00',result['explanation'])

    def test_saved_product_crud(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(seller_store,'DB',Path(temp)/'products.db'):
            created=self.client.post('/api/seller/products',json={'data':self.base})
            self.assertEqual(created.status_code,200,created.text)
            id=created.json()['id']
            self.assertEqual(len(self.client.get('/api/seller/products').json()),1)
            changed={**self.base,'title':'Updated item'}
            self.assertEqual(self.client.put(f'/api/seller/products/{id}',json={'data':changed}).status_code,200)
            self.assertEqual(self.client.get('/api/seller/products').json()[0]['data']['title'],'Updated item')
            action=self.client.get('/api/seller/actions').json()[0]
            self.assertEqual(action['basis'],'based on saved prices')
            self.assertIn('Need at least 3 comparable stores',action['message'])
            self.assertNotIn('Keep your price at 0.00',action['message'])
            self.assertEqual(self.client.delete(f'/api/seller/products/{id}').status_code,200)
            self.assertEqual(self.client.get('/api/seller/products').json(),[])

    def test_action_uses_saved_prices_with_currency(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(seller_store,'DB',Path(temp)/'products.db'):
            data={**self.base,'offers':[dict(o,confirmed=True) for o in self.base['offers']]}
            created=self.client.post('/api/seller/products',json={'data':data})
            self.assertEqual(created.status_code,200,created.text)
            action=self.client.get('/api/seller/actions').json()[0]
            self.assertEqual(action['basis'],'based on saved prices')
            self.assertEqual(action['message'],'You are the most expensive. You can lower by $35.00')
            self.assertIsNotNone(action['saved_at'])
