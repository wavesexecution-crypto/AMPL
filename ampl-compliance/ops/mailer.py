"""Mail delivery. Only the app credential is used, never a OneDrive user token."""
import os,sys,re,json,subprocess,threading,time,hashlib,sqlite3
from contextlib import closing
from datetime import datetime,date
from pathlib import Path
import requests
import accounts,health
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'search-service'))
sys.path.insert(0,str(ROOT/'calendar-service'))
import graph_client as graph
import database
SENDER='compliance@amplcapital.com'
CONFIG=ROOT/'private'/'mail.json'
cache={}
lock=threading.Lock()
wake=threading.Event()

def settings():
    if not CONFIG.exists():return {}
    return json.loads(CONFIG.read_text(encoding='utf-8-sig'))

def work(address):
    return bool(re.fullmatch(r'[a-z0-9_+.-]{1,64}@amplcapital[.]com',address))

def enabled():
    return settings().get('access') is True

def token():
    with lock:
        if cache.get('until',0)>time.time():return cache['value']
        client=os.getenv('AMPL_MAIL_CLIENT_ID')
        secret=os.getenv('AMPL_MAIL_CLIENT_SECRET')
        if not client and not secret:
            client=graph.CLIENT
            secret=os.getenv('AMPL_GRAPH_CLIENT_SECRET') or graph.load(graph.SECRET)
        if not client or not secret:raise RuntimeError('Incomplete app credentials')
        response=requests.post(graph.LOGIN+'/token',data=dict(client_id=client,client_secret=secret,
            grant_type='client_credentials',scope='https://graph.microsoft.com/.default'),timeout=12,allow_redirects=False)
        response.raise_for_status()
        data=response.json()
        cache.update(value=data['access_token'],until=time.time()+int(data['expires_in'])-180)
        return cache['value']

def render(payload):
    data=dict(payload)
    url=settings().get('url','').rstrip('/')
    data['link']=url+('/admin.html' if data['type']=='request' else '/') if url.startswith('https://') else None
    out=subprocess.run(['node',str(ROOT/'mail'/'render.cjs')],input=json.dumps(data).encode(),
        capture_output=True,timeout=10,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
    return json.loads(out.stdout)

class Uncertain(Exception):pass
class Retry(Exception):pass
class Rejected(Exception):pass

def deliver(address,payload):
    if not work(address):raise Rejected()
    if payload['type']=='test':
        if address!=settings().get('admin'):raise Rejected()
    elif not enabled() or (payload['type']=='reminder' and settings().get('reminders') is not True):raise Rejected()
    item=render(payload)
    if not item:raise Rejected()
    msg={'subject':item['subject'],'body':{'contentType':'HTML','content':item['html']},
        'attachments':item['attachments'],'toRecipients':[{'emailAddress':{'address':address}}]}
    bearer=token()
    try:
        r=requests.post('https://graph.microsoft.com/v1.0/users/'+SENDER+'/sendMail',
            headers={'Authorization':'Bearer '+bearer},json={'message':msg,'saveToSentItems':payload['type']!='otp'},
            timeout=20,allow_redirects=False)
    except requests.RequestException as exc:raise Uncertain() from exc
    if r.status_code==202:return
    if r.status_code==401:
        with lock:cache.clear()
        raise Retry(60)
    if r.status_code==429:
        wait=r.headers.get('Retry-After','60')
        seconds=int(wait) if wait.isdigit() else 60
        with closing(accounts.database()) as db,db:
            schema(db)
            db.execute("UPDATE outbox SET next_try=max(next_try,?) WHERE state='queued'",(time.time()+seconds,))
        raise Retry(seconds)
    if r.status_code>=500 or r.status_code==408:raise Uncertain()
    raise Rejected(r.status_code)

def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS outbox (
        id TEXT PRIMARY KEY, kind TEXT, recipient TEXT, payload TEXT, state TEXT,
        attempts INTEGER DEFAULT 0, next_try REAL, updated REAL, reason TEXT)""")

def enqueue(db,key,kind,address,**data):
    schema(db)
    now=time.time()
    db.execute("INSERT OR IGNORE INTO outbox(id,kind,recipient,payload,state,next_try,updated) VALUES(?,?,?,?,'queued',?,?)",
        (key,kind,address,json.dumps(data),now,now))

def decision(db,uid,kind):
    if not enabled():return
    row=db.execute('SELECT email FROM employees WHERE id=?',(uid,)).fetchone()
    if row:enqueue(db,kind+':'+uid,kind,row[0],uid=uid)

def calendar():
    with database.connect() as db:
        db.execute("SET LOCAL statement_timeout='8s'")
        return db.execute('SELECT cycle,tasks FROM ampl_compliance.current_calendar').fetchone()

def due(tasks,today):
    result={}
    for task in tasks:
        if task.get('done') or not task.get('due') or not task.get('id'):continue
        try:days=(date.fromisoformat(task['due'])-today).days
        except (TypeError,ValueError):continue
        if days<=3:result[str(task['id'])]=task
    return result

def finish(key,state,reason='',delay=0):
    with closing(accounts.database()) as db,db:
        db.execute('UPDATE outbox SET state=?,reason=?,updated=?,next_try=? WHERE id=?',
            (state,reason,time.time(),time.time()+delay,key))

def dispatch(key,kind,address,data,tries):
    try:
        deliver(address,dict(type=kind,**data))
    except Uncertain as exc:
        finish(key,'review','Delivery uncertain')
        health.observe('Mail delivery',exc)
    except Rejected as exc:
        finish(key,'failed','Rejected '+str(exc))
        health.observe('Mail delivery',exc)
        return False
    except Exception as exc:
        delay=max(60*2**(tries-1),exc.args[0] if isinstance(exc,Retry) else 0)
        finish(key,'queued' if tries<4 else 'failed',type(exc).__name__,delay)
        health.observe('Mail delivery',exc)
        return False
    else:
        finish(key,'accepted')
        health.record('Mail delivery','OK','Microsoft accepted message')
    return True

def process(reminders=False):
    cfg=settings()
    if not enabled() or (reminders and cfg.get('reminders') is not True):return
    now=datetime.now(health.IST)
    today=now.date().isoformat()
    with closing(accounts.database()) as db,db:
        schema(db)
        if reminders:
            if now.hour<9:return
            people=db.execute('SELECT id,email FROM employees WHERE approved=1').fetchall()
            if not people:return
            if not db.execute("SELECT 1 FROM outbox WHERE kind='reminder' AND state='queued'").fetchone() and db.execute("SELECT 1 FROM outbox WHERE id=?",('scan:'+today,)).fetchone():return
            cycle,tasks=calendar()
            active=due(tasks,now.date())
            for uid,address in people:
                for task in active:
                    key=hashlib.sha256(json.dumps([today,cycle,task,address]).encode()).hexdigest()
                    enqueue(db,key,'reminder',address,uid=uid,taskid=task,today=today,cycle=cycle)
            enqueue(db,'scan:'+today,'scan','')
            db.execute("UPDATE outbox SET state='accepted' WHERE id=?",('scan:'+today,))
        else:
            admin=cfg.get('admin','')
            if work(admin):
                for uid,label,email in db.execute('SELECT id,label,email FROM employees WHERE approved=0'):
                    enqueue(db,'request:'+uid,'request',admin,uid=uid,name=label,email=email)
        rows=db.execute("""SELECT id,kind,recipient,payload,attempts FROM outbox
            WHERE state='queued' AND next_try<=? AND (kind='reminder')=? ORDER BY updated LIMIT 8""",(time.time(),int(reminders))).fetchall()
    for key,kind,address,raw,attempts in rows:
        data=json.loads(raw)
        with closing(accounts.database()) as db,db:
            if not db.execute("UPDATE outbox SET state='sending',updated=?,attempts=attempts+1 WHERE id=? AND state='queued'",(time.time(),key)).rowcount:continue
            employee=db.execute('SELECT approved,email FROM employees WHERE id=?',(data['uid'],)).fetchone()
        valid=True
        if kind=='request':valid=employee==(0,data['email']) and address==settings().get('admin')
        if kind=='approved':valid=employee==(1,address)
        if kind=='declined':
            with closing(accounts.database()) as db:
                valid=not db.execute('SELECT 1 FROM employees WHERE email=?',(address,)).fetchone()
        if reminders:
            task=active.get(data['taskid'])
            valid=employee==(1,address) and data['today']==today and data['cycle']==cycle and bool(task)
            if valid:data={'today':today,'task':{'name':task['name'],'due':task['due']}}
        if not valid:
            finish(key,'cancelled')
            continue
        if not dispatch(key,kind,address,data,attempts+1):break

def tick():
    if not enabled():
        health.record('Employee email','Pending','Delivery disabled')
        health.record('Reminder scheduler','Pending','Reminders disabled')
        return
    with closing(accounts.database()) as db,db:
        schema(db)
        db.execute("UPDATE outbox SET state='review',reason='Interrupted' WHERE state='sending' AND updated<?",(time.time()-180,))
        count=db.execute("SELECT count(*) FROM outbox WHERE state IN ('review','failed')").fetchone()[0]
    health.record('Mail queue','Failed' if count else 'OK',f'{count} messages need review')
    process()
    if settings().get('reminders') is True:
        process(True)
        health.record('Reminder scheduler','OK','Daily at 09:00 IST')
    else:health.record('Reminder scheduler','Pending','Reminders disabled')

def run():
    while True:
        try:
            tick()
            health.record('Mail worker','OK','Scheduler running')
        except Exception as exc:health.observe('Mail worker',exc)
        wake.wait(20)
        wake.clear()
