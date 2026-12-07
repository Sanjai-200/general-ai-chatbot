import os
os.environ['MANAGEMENT_TOKEN']='test-only'
from fastapi.testclient import TestClient
from app import app, MODEL
c=TestClient(app); h={'Authorization':'Bearer test-only'}
assert c.get('/health').status_code==200
assert c.get('/admin/config').status_code==401
assert c.post('/admin/inject-fault',headers=h,json={'fault':'invalid_model'}).status_code==200
assert c.get('/admin/config',headers=h).json()['model']=='invalid-demo-model'
assert c.patch('/admin/config',headers=h,json={'model':MODEL}).status_code==200
assert c.patch('/admin/config',headers=h,json={'timeout':0}).status_code==400
assert c.get('/admin/config',headers=h).json()['model']==MODEL
from unittest.mock import patch
with patch('app.generate', return_value={'reply':'OK','request_id':'test'}):
    assert c.post('/chat',json={'message':'Hello'}).json()['reply']=='OK'
assert c.post('/admin/inject-fault',json={'fault':'timeout'}).status_code==401
print('Smoke tests passed')
