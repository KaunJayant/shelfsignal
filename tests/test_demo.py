"""Verify the public demo in a fresh interpreter."""
import os
import subprocess
import sys
import unittest

class DemoBoundaryTests(unittest.TestCase):
    def test_public_routes_limits_and_hosts(self):
        code = r'''
from fastapi.testclient import TestClient
from unittest.mock import patch
import app
with patch('monitor.run', side_effect=AssertionError('monitoring must not start')):
    with TestClient(app.app) as c:
        assert c.get('/config.js').text.strip() == 'window.SHELFSIGNAL_DEMO = true;'
        assert c.get('/api/seller/sample').status_code == 200
        for path in ['/api/watch', '/api/seller/products', '/api/seller/actions', '/api/benchmark', '/api/analyze', '/example.csv', '/openapi.json']:
            assert c.get(path).status_code == 404, path
        for path in ['/api/watch', '/api/seller/link', '/api/seller/products', '/api/export']:
            assert c.post(path, json={}).status_code == 404, path
        assert c.get('/', headers={'host':'example.invalid'}).status_code == 400
        assert c.get('/', headers={'host':'shelfsignal.onrender.com'}).status_code == 200
        offer={'store':'S','title':'Product','price':5,'in_stock':True}
        data={'title':'Product','price':10,'cost':5,'currency':'USD','offers':[offer]*51}
        assert c.post('/api/seller/analyze', json=data).status_code == 422
        data['offers']=[]
        assert c.post('/api/seller/analyze', json=data).status_code == 200
        assert c.post('/api/seller/analyze', content=b'x'*131073).status_code == 413
        assert c.post('/api/seller/csv', json={'text':'a'*100001,'currency':'USD'}).status_code == 413
'''
        env = {**os.environ, 'PUBLIC_DEMO':'1', 'RENDER_EXTERNAL_HOSTNAME':'shelfsignal.onrender.com'}
        result = subprocess.run([sys.executable,'-c',code], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)
