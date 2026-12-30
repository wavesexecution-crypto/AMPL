import pytest
import health
@pytest.fixture(autouse=True)
def isolated_health(tmp_path,monkeypatch):
    monkeypatch.setattr(health,'DB',tmp_path/'health.sqlite3')
    monkeypatch.setattr(dashboard.mailer,'settings',lambda:dict(access=True))

import accounts,dashboard,employee_auth,secrets
from contextlib import nullcontext
from unittest.mock import Mock

def test_roles(tmp_path,monkeypatch):
    monkeypatch.setattr(accounts,'DB',tmp_path/'test.sqlite3')
    monkeypatch.setenv('AMPL_MAIL_CLIENT_ID','test')
    monkeypatch.setenv('AMPL_MAIL_CLIENT_SECRET','test')
    mail=Mock()
    monkeypatch.setattr(employee_auth,'send',mail)
    monkeypatch.setattr(employee_auth,'sent',{})
    monkeypatch.setattr(employee_auth,'challenges',{})
    monkeypatch.setattr(dashboard,'connect',nullcontext)
    monkeypatch.setattr(dashboard,'sync',lambda c,d:dict(revision=2))
    monkeypatch.setattr(dashboard,'api',lambda p,d:dict(ok=True))
    a,e=dashboard.app.test_client(),dashboard.app.test_client()
    base=dashboard.origin
    def post(c,url,data={},uid='admin'):
        return c.post('/api/'+url,base_url=base,json=data,headers={'Origin':base,'X-Account':uid})
    def get(c,url):return c.get(url,base_url=base)
    for path in ['/','/admin.html','/js/calendar.js']:
        assert get(e,path).location=='/login'
    for path in ['calendar','status','search','preview','employees']:assert post(e,path).status_code==401
    pw=secrets.token_urlsafe(18)
    setup={'name':'admin','setup':accounts.setup_code(),'password':pw}
    assert post(a,'login',setup).status_code==200
    assert post(e,'login',setup).status_code==400
    assert get(a,'/').location=='/admin.html'
    assert b'Aditya V Kanoria' in get(a,'/admin.html').data
    assert post(a,'calendar',{'year':2026}).status_code==200
    assert post(a,'calendar',{'year':2026,'tasks':[]}).status_code==403
    assert post(a,'search').status_code==200
    assert post(a,'logout').status_code==200
    assert post(a,'search').status_code==401
    assert post(a,'login',{'name':'admin','password':pw}).status_code==200
    assert post(e,'code',{'label':'test','email':'test@example.com'}).status_code==400
    def request(n):
        employee_auth.sent.clear()
        ticket=post(e,'code',dict(label='Test',email=f'test{n}@amplcapital.com')).json['ticket']
        return dict(name='employee',code=mail.call_args.args[1],ticket=ticket)
    old=request(1)
    next(iter(employee_auth.challenges.values()))[2]=0
    assert post(e,'login',old).status_code==401
    for i in range(3):
        code=request(i)
        assert post(e,'login',code).json['pending']
        assert post(e,'login',code).status_code==401
        uid=post(a,'employees').json['employees'][-1][0]
        assert post(a,'employees',dict(id=uid,action='approve')).status_code==(409 if i==2 else 200)
    assert post(e,'login',request(0)).json['home']=='/'
    uid=get(e,'/api/session').json['name']
    assert get(e,'/admin.html').location=='/'
    assert post(e,'calendar',{'year':2026,'tasks':[]},uid).status_code==200
    assert post(e,'employees',{},uid).status_code==403
    assert post(e,'search',{},uid).status_code==200
    assert post(a,'employees',dict(id=uid,action='remove')).status_code==200
    assert post(e,'search',{},uid).status_code==401
def test_pilot(tmp_path,monkeypatch):
    monkeypatch.setattr(accounts,'DB',tmp_path/'pilot.sqlite')
    for role in ['pilot-admin','pilot-employee']:
        c=dashboard.app.test_client()
        def post(path,data):
            return c.post('/api/'+path,json=data,base_url=dashboard.origin,headers={'Origin':dashboard.origin,'X-Account':role})
        invitation=dict(name='pilot',invitation=accounts.invite(role,'Amey'))
        assert post('login',invitation).status_code==200
        assert post('login',invitation).status_code==401
        assert post('employees',{}).status_code==403
        if role=='pilot-admin':assert post('calendar',dict(year=2026,tasks=[])).status_code==403
        assert post('logout',{}).status_code==200
def test_decisions(tmp_path,monkeypatch):
    monkeypatch.setattr(accounts,'DB',tmp_path/'requests.sqlite')
    client=dashboard.app.test_client()
    def post(path,**data):
        return client.post('/api/'+path,json=data,base_url=dashboard.origin,headers={'Origin':dashboard.origin,'X-Account':'admin'})
    assert post('login',name='admin',password=secrets.token_urlsafe(),setup=accounts.setup_code()).status_code==200
    a,_=accounts.employee_session('a@example.com','A')
    b,_=accounts.employee_session('b@example.com','B')
    assert len(post('employees').json['employees'])==2
    assert post('employees',action='approve',id=a).status_code==200
    assert post('employees',action='decline',id=a).status_code==409
    assert post('employees',action='decline',id=b).json['employees']==[[a,'A','a@example.com',1]]
