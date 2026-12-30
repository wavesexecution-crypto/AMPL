"""Offline checks for the online dashboard. The database is mocked; nothing live is touched."""
import sys,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'api'))
import index
class Db:
    """Answers the session lookup; records every other statement."""
    def __init__(s,user=None):s.user,s.sql=user,[]
    def __enter__(s):return s
    def __exit__(s,*a):return False
    def execute(s,q,p=()):
        s.sql.append(q);s.q=q;return s
    def fetchone(s):
        if 'hosted_sessions' in s.q:return s.user
        if 'select revision,tasks' in s.q:return (4,[{'name':'Sample'}])
        if 'update ampl_compliance.cycles' in s.q:return (5,)
        if 'from ampl_compliance.hosted_auth' in s.q:return (None,None,None,None)
    def fetchall(s):return []
ORIGIN={'Origin':'https://test.local'}
class Hosted(unittest.TestCase):
    def call(s,path,data=None,user=None,headers=None):
        c=index.app.test_client()
        db=Db(user)
        if user:
            c.set_cookie('__Host-ampl','x',domain='test.local',secure=True)
            headers={'X-Account':user[0],**(headers or {})}
        with patch.object(index,'connect',lambda:db):
            kw=dict(base_url='https://test.local',headers={**ORIGIN,**(headers or {})})
            r=c.get(path,**kw) if data is None else c.post(path,json=data,**kw)
        s.db=db;return r
    admin=('admin','Admin');staff=('e1','Staff')
    def test_anonymous(s):
        for p in ('/CLAUDE.md','/service.py','/api/index.py','/views/index.html'):s.assertEqual(s.call(p).status_code,404)
        for p in ('/','/admin.html'):
            s.assertEqual(s.call(p).headers['Location'],'/login')
        s.assertEqual(s.call('/login').status_code,200)
        for p in ('calendar','search','status','preview','employees'):
            s.assertEqual(s.call('/api/'+p,{'year':2026}).status_code,401)
        s.assertEqual(s.call('/api/onedrive/abc').status_code,401)
        s.assertEqual(s.db.sql,[])
    def test_documents_off_when_signed_in(s):
        for user in (s.admin,s.staff):
            for p in ('search','status','preview'):
                s.assertEqual(s.call('/api/'+p,{'query':'pan','id':'a'},user).status_code,503)
            s.assertEqual(s.call('/api/onedrive/abc',None,user).status_code,503)
        for m in ('library','graph_client','server'):s.assertNotIn(m,sys.modules)
    def test_calendar(s):
        s.assertEqual(s.call('/api/calendar',{'year':2026},s.admin).json,{'revision':4,'tasks':[{'name':'Sample'}]})
        save={'year':2026,'tasks':[{'name':'A'}],'revision':4}
        s.assertEqual(s.call('/api/calendar',save,s.admin).json,{'revision':5})
        s.assertEqual(s.call('/api/calendar',save,s.admin,{'X-Account':'e1'}).status_code,403)
        s.assertEqual(s.call('/api/calendar',save).status_code,401)
        s.assertEqual(s.call('/api/calendar',save,s.staff).json,{'revision':5})
        s.assertEqual(s.call('/api/calendar',save,s.staff,{'Origin':'https://evil.example'}).status_code,403)
    def test_pages_and_sign_in(s):
        r=s.call('/admin.html',None,s.admin);s.assertEqual(r.status_code,200);s.assertIn('session.js',r.text)
        s.assertEqual(s.call('/',None,s.staff).status_code,200)
        s.assertEqual(s.call('/admin.html',None,s.staff).status_code,302)
        s.assertEqual(s.call('/CLAUDE.md',None,s.admin).status_code,404)
        s.assertEqual(s.call('/api/code',{'email':'a@amplcapital.com'}).status_code,503)
        s.assertEqual(s.call('/api/login',{'name':'employee'}).status_code,401)
        s.assertEqual(s.call('/api/login',{'name':'admin','password':'x'*14}).status_code,401)
if __name__=='__main__':unittest.main()
