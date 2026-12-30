import pytest
from datetime import datetime,timedelta
from unittest.mock import Mock
import accounts,mailer as m,health,dashboard,employee_auth

@pytest.fixture
def setup(tmp_path,monkeypatch):
    monkeypatch.setattr(accounts,'DB',tmp_path/'db')
    monkeypatch.setattr(health,'DB',tmp_path/'health')
    cfg=dict(admin=m.SENDER,access=True,reminders=True,url='https://example.com')
    monkeypatch.setattr(m,'settings',lambda:cfg)
    monkeypatch.setattr(m,'calendar',lambda:(2026,[]))
    monkeypatch.setattr(m,'token',lambda:'mock')
    post=Mock(return_value=Mock(status_code=202))
    monkeypatch.setattr(m.requests,'post',post)
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return cls(2026,12,27,9,tzinfo=tz)
    monkeypatch.setattr(m,'datetime',Clock)
    return cfg,post

def test_access_flow(setup):
    cfg,post=setup
    employee_auth.send('user@amplcapital.com','123456')
    body=post.call_args.kwargs['json']
    assert '123456' in body['message']['body']['content']
    assert not body['saveToSentItems'] and body['message']['attachments'][0]['isInline']
    a,_=accounts.employee_session('a@amplcapital.com','A <hi>')
    b,_=accounts.employee_session('b@amplcapital.com','B')
    m.tick();m.tick()
    assert post.call_count==3
    assert post.call_args.kwargs['json']['message']['toRecipients'][0]['emailAddress']['address']==m.SENDER
    ctx=dashboard.app.test_client()
    def call(path,**data):
        return ctx.post('/api/'+path,base_url=dashboard.origin,json=data,headers={'Origin':dashboard.origin,'X-Account':'admin'})
    assert call('login',name='admin',setup=accounts.setup_code(),password='mock-long-password').status_code==200
    assert call('employees',id=a,action='approve').status_code==200
    assert call('employees',id=b,action='decline').status_code==200
    m.tick();m.tick()
    subjects=[r.kwargs['json']['message']['subject'] for r in post.call_args_list]
    assert len(subjects)==5 and 'approved' in subjects[-2] and 'declined' in subjects[-1]

def test_deadlines(setup,monkeypatch):
    cfg,post=setup
    for name in 'xy':
        uid,_=accounts.employee_session(name+'@amplcapital.com',name)
        with accounts.database() as db:db.execute('UPDATE employees SET approved=1 WHERE id=?',(uid,))
    tasks=[dict(id=str(n),name='Task',due=(m.datetime.now().date()+timedelta(days=n)).isoformat()) for n in [-4,0,1,2,3,4]]
    tasks.extend([dict(id='done',name='Done',done=True,due='2026-12-27'),dict(id='blank',name='Blank',due='')])
    monkeypatch.setattr(m,'calendar',lambda:(2026,tasks))
    cfg['reminders']=False
    m.tick()
    assert not post.called
    cfg['reminders']=True
    for _ in range(3):m.tick()
    assert post.call_count==10
    assert len(set(c.kwargs['json']['message']['subject'] for c in post.call_args_list))==5

def test_uncertain_and_throttle(setup):
    cfg,post=setup
    accounts.employee_session('a@amplcapital.com','A')
    post.return_value=Mock(status_code=429,headers={'Retry-After':'180'})
    m.tick();m.tick()
    assert post.call_count==1
    with accounts.database() as db:db.execute('UPDATE outbox SET next_try=0')
    post.side_effect=m.requests.Timeout()
    m.tick();m.tick()
    with accounts.database() as db:assert db.execute('SELECT state FROM outbox').fetchone()[0]=='review'
    assert post.call_count==2

def test_disabled_and_app_credential(setup,monkeypatch):
    cfg,post=setup
    cfg['access']=False
    m.tick()
    with pytest.raises(m.Rejected):employee_auth.send('employee@amplcapital.com','000000')
    assert not post.called

def test_app_only(monkeypatch):
    for key in ('AMPL_MAIL_CLIENT_ID','AMPL_MAIL_CLIENT_SECRET','AMPL_GRAPH_CLIENT_SECRET'):monkeypatch.delenv(key,raising=False)
    monkeypatch.setattr(m,'cache',{})
    monkeypatch.setattr(m.graph,'load',lambda path:'app-only' if path==m.graph.SECRET else None)
    req=Mock()
    req.return_value.json.return_value=dict(access_token='mock',expires_in=3600)
    monkeypatch.setattr(m.requests,'post',req)
    assert m.token()=='mock'
    assert req.call_args.kwargs['data']['client_secret']=='app-only'
    assert req.call_args.kwargs['data']['grant_type']=='client_credentials'
