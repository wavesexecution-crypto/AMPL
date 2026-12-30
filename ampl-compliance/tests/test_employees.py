"""Full sign-in and approval flow. Mail is mocked; an in-memory SQLite database stands in for Neon."""
import json,os,re,sqlite3,sys,unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'api'))
import index,employees,mail
S='ampl_compliance.'
class Db:
    """Runs the app's PostgreSQL statements on SQLite. skew moves the clock."""
    def __init__(s):
        s.skew=0;s.c=sqlite3.connect(':memory:',check_same_thread=False)
        s.c.create_function('later',2,lambda n,u:(datetime.now(timezone.utc)+timedelta(seconds=s.skew)+timedelta(**{u:n})).isoformat())
        s.c.executescript('''create table hosted_keys(name text primary key,value text not null);
        create table hosted_sessions(digest text primary key,name text not null,label text not null,expires text not null);
        create table hosted_employees(id text primary key,email text unique not null,label text not null,approved boolean not null default false);
        create table hosted_auth(id int primary key,password text,setup text,until_ts text,attempts int default 0,blocked text);
        create table hosted_otp(ticket text primary key,email text unique not null,label text not null,digest text not null,expires text,attempts int default 0);
        create table cycles(cycle int primary key,tasks text,revision int default 1,updated_at text);
        insert into cycles(cycle,tasks) values(2026,'[{"id":"t1","name":"Sample filing","due":"2026-12-31","taken":false,"done":false}]');''')
    def __enter__(s):return s
    def __exit__(s,kind,*a):s.c.rollback() if kind else s.c.commit()
    def execute(s,q,p=()):
        if q.startswith(('lock table','select pg_advisory')):return s
        q=re.sub(r"now\(\)\+interval '(\d+) (\w+)'",r"later(\1,'\2')",q.replace(S,'')).replace('now()',"later(0,'hours')")
        s.r=s.c.execute(q.replace('%s','?').replace(' for update',''),[json.dumps(x.obj) if hasattr(x,'obj') else x for x in p]);return s
    def fix(s,row):return tuple(json.loads(x) if isinstance(x,str) and x.startswith('[{') else x for x in row) if row else row
    def fetchone(s):return s.fix(s.r.fetchone())
    def fetchall(s):return s.r.fetchall()
    def one(s,q):return s.c.execute(q).fetchone()[0]
SET={'AMPL_MAIL_CLIENT_ID':'id','AMPL_MAIL_CLIENT_SECRET':'test-value'}
class Employees(unittest.TestCase):
    def setUp(s):
        s.db=Db();s.sent=[]
        for p in (patch.object(index,'connect',lambda:s.db),patch.object(employees,'connect',lambda:s.db),patch.dict(os.environ,SET),
            patch.object(mail,'send_code',lambda a,c,m:s.sent.append((a,c)))):p.start();s.addCleanup(p.stop)
    def post(s,path,data,c=None,who=None,ip='1.1.1.1'):
        return (c or index.app.test_client()).post(path,json=data,base_url='https://test.local',
            headers={'Origin':'https://test.local','X-Forwarded-For':ip,**({'X-Account':who} if who else {})})
    def ask(s,email='one@amplcapital.com',**k):return s.post('/api/code',{'email':email,'label':'Emp One'},**k)
    def enter(s,ticket,code,c=None):return s.post('/api/login',{'name':'employee','ticket':ticket,'code':code},c)
    def signin(s,email='one@amplcapital.com',c=None,ip='1.1.1.1'):
        t=s.ask(email,ip=ip).json['ticket'];return s.enter(t,s.sent[-1][1],c)
    def admin(s):
        c=index.app.test_client()
        with s.db:index_token='adm';s.db.execute("insert into ampl_compliance.hosted_sessions values(%s,'admin','A',now()+interval '8 hours')",(index.digest(index_token),))
        c.set_cookie('__Host-ampl',index_token,domain='test.local',secure=True);return c
    def past(s,sec):
        """Pretend earlier requests happened sec seconds ago."""
        v={k:[t-sec for t in x] for k,x in json.loads(s.db.one("select value from hosted_keys where name='otp-rate'")).items()}
        s.db.c.execute("update hosted_keys set value=?",(json.dumps(v),))
    def test_off_without_settings(s):
        for gone in SET:
            with patch.dict(os.environ):
                del os.environ[gone]
                s.assertEqual(s.ask().status_code,503)
                with s.assertRaises(RuntimeError):MAIL_SEND('a@amplcapital.com','123456',5)
        s.assertEqual((s.sent,s.db.one('select count(*) from hosted_otp')),([],0))
    def test_company_addresses_only(s):
        for bad in ('a@gmail.com','a@amplcapital.com.evil.com','a@amplcapital.com,b@x.com','a@x.com\n@amplcapital.com','@amplcapital.com',None,['a']):
            s.assertEqual(s.ask(bad).status_code,400,bad)
        s.assertEqual(s.sent,[])
    def test_same_answer_for_known_and_unknown(s):
        s.signin();s.db.c.execute('update hosted_employees set approved=true');s.past(61)
        a,b=s.ask(),s.ask('nobody@amplcapital.com')
        s.assertEqual((a.status_code,set(a.json)),(b.status_code,set(b.json)))
        s.assertEqual(s.ask().json,s.ask('nobody@amplcapital.com').json)
    def test_full_flow(s):
        r=s.signin();s.assertEqual(r.json,{'pending':True});s.assertNotIn('Set-Cookie',r.headers)
        adm=s.admin();rows=s.post('/api/employees',{},adm,'admin').json['employees']
        s.assertEqual(rows[0][1:],['Emp One','one@amplcapital.com',0]);uid=rows[0][0]
        s.assertEqual(s.post('/api/employees',{'id':uid,'action':'approve'},adm,'admin').json['employees'][0][3],1)
        s.past(61);c=index.app.test_client();s.assertEqual(s.signin(c=c).json,{'home':'/'})
        s.assertEqual(c.get('/',base_url='https://test.local').status_code,200)
        got=s.post('/api/calendar',{'year':2026},c,uid).json;got['tasks'][0]['taken']=True
        s.assertEqual(s.post('/api/calendar',{'year':2026,**got},c,uid).json,{'revision':2})
        s.assertEqual(s.post('/api/employees',{},c,uid).status_code,403)
        s.assertEqual(s.post('/api/calendar',{'year':2026,**got},adm,'admin').json,{'conflict':True})
        now=s.post('/api/calendar',{'year':2026},adm,'admin').json;s.assertTrue(now['tasks'][0]['taken'])
        s.assertEqual(s.post('/api/calendar',{'year':2026,**now},adm,'admin').json,{'revision':3})
        s.assertEqual(s.post('/api/calendar',{'year':2026,**now},c,uid).json,{'conflict':True})
        s.post('/api/employees',{'id':uid,'action':'remove'},adm,'admin')
        s.assertEqual(s.post('/api/calendar',{'year':2026},c,uid).status_code,401)
    def test_two_employee_limit_and_decline(s):
        adm=s.admin()
        for i in range(3):s.signin(f'e{i}@amplcapital.com')
        ids=[r[0] for r in s.post('/api/employees',{},adm,'admin').json['employees']]
        got=[s.post('/api/employees',{'id':i,'action':'approve'},adm,'admin').status_code for i in ids]
        s.assertEqual(got,[200,200,409])
        s.assertEqual(len(s.post('/api/employees',{'id':ids[2],'action':'decline'},adm,'admin').json['employees']),2)
    def test_code_single_use_expiry_and_guesses(s):
        t=s.ask().json['ticket'];code=s.sent[-1][1];wrong='000000' if code!='000000' else '111111'
        s.assertEqual(s.enter(t,code).status_code,200);s.assertEqual(s.enter(t,code).status_code,401)
        s.past(61);t=s.ask().json['ticket'];code=s.sent[-1][1];wrong=f'{(int(code)+1)%1000000:06d}'
        for _ in range(5):s.assertEqual(s.enter(t,wrong).status_code,401)
        s.assertEqual(s.enter(t,code).status_code,401)
        s.past(61);t=s.ask().json['ticket'];s.db.skew=301;s.assertEqual(s.enter(t,s.sent[-1][1]).status_code,401);s.db.skew=0
        s.past(61);old=s.ask().json['ticket'];oldcode=s.sent[-1][1];s.past(61);s.ask();s.assertEqual(s.enter(old,oldcode).status_code,401)
        for bad in (None,5,'12345','12345a','１２３４５６'):s.assertEqual(s.enter(t,bad).status_code,401)
    def test_limits(s):
        s.assertEqual(s.ask().status_code,200);s.assertEqual(s.ask().status_code,429)
        for _ in range(5):s.past(61);s.assertEqual(s.ask().status_code,200)
        s.past(61);s.assertEqual(s.ask().status_code,429)
        for i in range(4):s.assertEqual(s.ask(f'p{i}@amplcapital.com').status_code,200)
        s.assertEqual(s.ask('p9@amplcapital.com').status_code,429)
        for i in range(20):s.assertEqual(s.ask(f'q{i}@amplcapital.com',ip=f'2.2.2.{i}').status_code,200)
        s.assertEqual(s.ask('z@amplcapital.com',ip='3.3.3.3').status_code,429)
        s.past(3601);s.assertEqual(s.ask().status_code,200)
    def test_secrets_not_stored_and_send_failure(s):
        t=s.ask().json['ticket'];dump='\n'.join(s.db.c.iterdump())
        s.assertNotIn(t,dump);s.assertNotIn("'"+s.sent[-1][1]+"'",dump);s.past(61)
        def fail(*a):raise RuntimeError('x')
        with patch.object(mail,'send_code',fail):r=s.ask()
        s.assertEqual(r.status_code,503);s.assertEqual(s.db.one('select count(*) from hosted_otp'),0)
    def test_mail_request(s):
        calls=[]
        class R:
            def __init__(r,code):r.status_code=code
            def json(r):return {'access_token':'tok'}
        def post(url,**k):calls.append((url,k));return R(200 if 'login.' in url else 202)
        with patch.object(mail.requests,'post',post):MAIL_SEND('one@amplcapital.com','482915',5)
        url,k=calls[1];s.assertEqual(url,'https://graph.microsoft.com/v1.0/users/compliance@amplcapital.com/sendMail')
        s.assertIn('482915',k['json']['message']['body']['content']);s.assertIs(k['json']['saveToSentItems'],False)
        s.assertNotIn('AMPL_GRAPH',Path(mail.__file__).read_text().split('"""')[2])
MAIL_SEND=mail.send_code
if __name__=='__main__':unittest.main()
