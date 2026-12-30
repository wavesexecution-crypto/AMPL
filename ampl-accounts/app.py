import logging
# Avoid emitting URLs containing local query filters or private identifiers.
logging.getLogger('werkzeug').setLevel(logging.ERROR)
import backend
import workspace as ws
import intake,sys
from flask import url_for
from flask import Flask, g, request, session, abort, render_template, redirect, send_file, flash
from werkzeug.security import generate_password_hash, check_password_hash
from pathlib import Path
from datetime import date, timedelta
import sqlite3, os, secrets, json, re, io, csv

root=Path(__file__).parent
folder=Path(os.environ.get('ACCOUNTS_DATA_DIR') or root/'private')
folder.mkdir(exist_ok=True)
app=Flask(__name__)
app.config.update(SECRET_KEY=os.environ.get('ACCOUNTS_SESSION_KEY') or secrets.token_hex(),SESSION_COOKIE_SAMESITE='Strict',PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),MAX_CONTENT_LENGTH=5000000,MAX_FORM_MEMORY_SIZE=3000000,MAX_FORM_PARTS=1600,TRUSTED_HOSTS=['localhost','127.0.0.1'])
modules=['Overview','Financial reports','Task bar','Payables','Receivables','Files','Regulator mail','GST & TDS','Audit queries','Activity']
flows=[
'','Draft>Validated>Reconciled>Submitted>Approved>Published',
'Open>In progress>Submitted>Completed','Pending>Verified>Submitted>Approved','Pending>Verified>Submitted>Approved',
'Active>Archived','Received>Preparing>Submitted>Approved>Acknowledged>Closed',
'Preparing>Reconciled>Submitted>Approved>Filed','Open>In review>Submitted>Closed']
fields=['','Category','Priority','Vendor','Customer','Folder','Regulator','Return type','Risk']
actions=['read','create','update','approve','lock','export','consolidate']
roles={'Aisha':('Administrator',6),'Mira':('Employee',3),'Dev':('Reviewer',4),'Sam':('Management',1),'Alex':('Technical admin',0)}
def connect():
    db=sqlite3.connect(folder/'accounts.db',isolation_level=None)
    db.row_factory=sqlite3.Row
    db.execute('pragma foreign_keys=on')
    return db

def init():
    db=connect()
    if not db.execute('pragma user_version').fetchone()[0]:
        db.executescript((root/'migrations/001.sql').read_text())
    db.execute('begin immediate')
    if db.execute('pragma user_version').fetchone()[0]==1:
        db.executescript((root/'migrations/002.sql').read_text())
        db.execute('begin immediate')
    if not db.execute('select 1 from staff').fetchone():
        for e in ['Atlas Demo','Birch Demo']:
            db.execute('insert into entity values(?)',(e,))
        for u,(role,n) in roles.items():
            pw=secrets.token_urlsafe(10)
            with (folder/'demo-login.txt').open('a',encoding='utf8') as credentials:
                print(u,pw,file=credentials)
            db.execute('insert into staff values(?,?,?)',(u,role,generate_password_hash(pw)))
            for e in ['Atlas Demo','Birch Demo']:
                if u=='Mira' and e!='Atlas Demo': continue
                for k in range(10):
                    if u=='Sam' and k!=0: continue
                    for a in (['read','consolidate'] if u=='Sam' else actions[:n]):
                        db.execute('insert into grants values(?,?,?,?)',(u,e,k,a))
        for j,e in enumerate(['Atlas Demo','Birch Demo']):
            for i in range(6):
                d=(date.today().replace(day=1)-timedelta(days=28*i)).replace(day=1)
                for k,t in enumerate(['','Operating income','Close monthly books','Studio rent','Consulting fee','Review folder','Information request','Monthly return','Expense evidence']):
                    if not k or (i and k not in (3,4)): continue
                    amt=((32000 if k==3 else 84000)+i*1357+j*2500)*100 if k in (3,4) else 0
                    state='Approved' if amt else flows[k].split('>')[0]
                    db.execute('insert into item(entity,kind,ref,title,day,due,owner,maker,state,amount,details) values(?,?,?,?,?,?,?,?,?,?,?)',(e,k,f'D{k}-{i}',t,str(d),str(d+timedelta(days=16)),'Mira' if not j else 'Dev','Dev',state,amt,json.dumps({fields[k]:'Demo','Base':money(amt)})))
    ws.setup(db)
    intake.setup(db)
    backend.migrate(db,root)
    db.commit()
    db.close()

@app.template_filter('display_name')
def display_name(user):
    return 'Aditya V Kanoria' if user=='Aisha' else user

def money(n):
    a,b=divmod(abs(n),100)
    s=str(a)
    return ('-' if n<0 else '')+re.sub(r'(\d)(?=(\d\d)+\d$)',r'\1,',s)+f'.{b:02}'
def cents(s):
    if not re.fullmatch(r'-?\d{1,11}(\.\d{1,2})?',s or '0'): abort(400)
    a,_,b=(s or '0').lstrip('-').partition('.')
    return (-1 if s.startswith('-') else 1)*(int(a)*100+int(b.ljust(2,'0')))
def day(s):
    return date.fromisoformat(s).isoformat()
app.jinja_env.filters.update(money=money,ind=lambda s:date.fromisoformat(s).strftime('%d/%m/%Y'))
@app.before_request
def start():
    if request.endpoint=='static':return
    g.db=connect()
    g.q=g.db.execute
    # All existing grants queries, including HTML and linked records, see only
    # workspace-authorized assignments. This view lasts for one request.
    g.q('''create temp view grants as select a.* from main.grants a
        join main.accounts_access x on x.entity=a.entity and x.user=a.user
        join main.accounts_wall w on w.entity=x.entity where x.application='accounts' ''')
    g.u=session.get('user')
    session.setdefault('token',secrets.token_urlsafe())
    is_api=request.path.startswith('/api/')
    if is_api and not g.u:abort(401)
    if request.method in ('POST','PUT','DELETE','PATCH'):
        token=request.headers.get('X-CSRF-Token') or request.form.get('token')
        if token!=session['token']:
            if request.endpoint=='login':
                # Discard stale credentials and fetch a fresh form after session rotation.
                return redirect(url_for('login',expired=1),code=303)
            abort(403)
        g.q('begin immediate')
    if is_api:
        if not g.db.in_transaction:g.q('begin')
        backend.authorize(sys.modules[__name__])
    if request.endpoint not in ('login','static') and not g.u: return redirect('/login')
@app.teardown_request
def close(err):
    if 'db' in g:g.db.close()
@app.after_request
def finish(r):
    if r.status_code<400 and 'db' in g:g.db.commit()
    if request.path.startswith('/api/') and r.status_code>=400 and not r.is_json:
        r.set_data(json.dumps(dict(status=r.status_code,error='Request rejected')))
        r.mimetype='application/json'
    policy = "default-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
    # Annotation overlays inject styles into the local HTML document.
    if (request.remote_addr in ('127.0.0.1', '::1')
            and request.endpoint in ('main', 'login', 'centre','bank_page')
            and r.mimetype == 'text/html' and r.status_code == 200
            and 'Content-Disposition' not in r.headers):
        policy += "; style-src 'self' 'unsafe-inline'"
    r.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Content-Security-Policy':policy})
    return r
@app.route('/login',methods=['GET','POST'])
def login():
    if request.method=='POST':
        u=request.form['user']
        if u in ('Aditya V Kanoria','Ayesha'):u='Aisha'
        row=g.q('select password from staff where name=?',(u,)).fetchone()
        if row and check_password_hash(row[0],request.form['password']):
            session.clear()
            session.update(user=u,token=secrets.token_urlsafe())
            session.permanent=True
            g.q("insert into event(user,action) values(?,'Login')",(u,))
            return redirect('/')
        flash('Check your local credentials.')
    return render_template('login.html',roles=roles)
@app.post('/logout')
def logout():
    session.clear()
    return redirect('/login')
def can(k,a='read'):
    return bool(g.scope) and all(g.q('select 1 from grants where user=? and entity=? and module=? and action=?',(g.u,e,k,a)).fetchone() for e in g.scope)
def require(k,a='read'):
    if not can(k,a): abort(403)
def log(i,a):
    g.q('insert into event(user,entity,id,action,snapshot) values(?,?,?,?,?)',(g.u,g.e,i,a,json.dumps(dict(record(i))) if i else '{}'))
def record(i):
    r=g.q('select *,coalesce((select sum(value) from settlement where id=item.id),0)+coalesce((select sum(value) from credit where id=item.id),0) paid from item where entity=? and id=?',(g.e,i)).fetchone()
    if not r:abort(404)
    require(r['kind'])
    return r
def unlocked(d):
    if g.q('select 1 from locks where entity=? and month=?',(g.e,d[:7])).fetchone():abort(409,'Period locked')
def attach(i,v):
    f=request.files.get('file')
    if f and f.filename:
        data=f.read()
        if not data or Path(f.filename).suffix.lower() not in ['.pdf','.csv','.txt','.png','.jpg']:abort(400)
        g.q('insert into attachment values(?,?,?,?,?)',(g.e,i,v,Path(f.filename).name,data))
def mutate(k,staff):
    f=request.form
    a=f['action']
    if k==1 and a in ('Preview','Import'):
        import ledger
        require(k,'create')
        g.q("delete from staging where created<datetime('now','-30 minutes')")
        if a=='Preview':
            batch=ledger.parse(request.files['source'].read(),f['columns'],day,cents)
            key=secrets.token_urlsafe()
            g.q('insert into staging(key,entity,user,payload) values(?,?,?,?)',(key,g.e,g.u,json.dumps(batch)))
        else:
            staged=g.q('select payload from staging where key=? and entity=? and user=?',(f['batch'],g.e,g.u)).fetchone()
            if not staged:abort(409,'Preview expired')
            batch=json.loads(staged[0])
        for ref,title,d,category,value in batch:
            unlocked(d)
            if g.q('select 1 from item where entity=? and kind=1 and ref=?',(g.e,ref)).fetchone():abort(409,'Duplicate reference '+ref)
            if a=='Import':
                i=g.q("insert into item(entity,kind,ref,title,day,due,owner,maker,state,amount,details) values(?,1,?,?,?,?,?,?,'Draft',?,?)",(g.e,ref,title,d,d,g.u,g.u,value,json.dumps({'Category':category}))).lastrowid
                log(i,'Create')
        if a=='Preview':return render_template('import.html',batch=batch,key=key)
        g.q('delete from staging where key=?',(f['batch'],))
        return log(None,'Imported '+str(len(batch))+' entries')
    if a=='Reopen period' and not f.get('reason','').strip():abort(400,'Reopening reason required')
    if a in ('Lock','Reopen period'):
        require(0,'lock')
        month=day(f['month']+'-01')[:7]
        g.q('insert into locks values(?,?)' if a=='Lock' else 'delete from locks where entity=? and month=?',(g.e,month))
        return log(None,a+' '+month+' '+f.get('reason','').strip())
    if not 1<=k<=8:abort(403)
    if k==6 and a=='Track':
        i=ws.track(require,unlocked,log)
        from flask import url_for
        return redirect(url_for('main',k=6,e=g.e,m=str(date.today())[:7],_anchor=f'mail-{i}'))
    if k==8 and a=='Snapshot':return ws.snapshot(require,log)
    if a=='Create':
        require(k,'create')
        d,due=day(f['day']),day(f['due'])
        unlocked(d)
        if due<d or f['owner'] not in staff or not f['ref'].strip() or not f['title'].strip():abort(400)
        p=f.get('parent') or None
        if p:record(int(p))
        info={x:f[x].strip() for x in [fields[k],'Notes','Base','CGST','SGST','IGST','TDS','Adjustment','Priority','Registration','Quarter','Period','Tags'] if x in f}
        ws.details(k,info)
        if k==1 and info.get('Category') not in ws.options['Category']:abort(400)
        amount=0
        if k in (1,3,4):
            amount=cents(f['Base'])
            if k!=1:
                c,s,h,t,b=[cents(f[x]) for x in ('CGST','SGST','IGST','TDS','Adjustment')]
                if min(c,s,h,t)<0 or (h and (c or s)) or amount<=0:abort(400)
                amount+=c+s+h-t+b
                if amount<=0:abort(400)
        i=g.q('insert into item(entity,kind,ref,title,day,due,owner,maker,state,amount,details,parent) values(?,?,?,?,?,?,?,?,?,?,?,?)',(g.e,k,f['ref'].strip().upper(),f['title'].strip(),d,due,f['owner'],g.u,flows[k].split('>')[0],amount,json.dumps(info),p)).lastrowid
        if k==2:ws.generate(i,log,unlocked)
        attach(i,1)
        return log(i,a)
    i=int(f['id'])
    r=record(i)
    if r['kind']!=k:abort(403)
    unlocked(r['day'])
    if int(f['version'])!=r['version']:abort(409,'Record changed. Reload.')
    state=r['state']
    owner=r['owner']
    maker=r['maker']
    steps=flows[k].split('>')
    require(k,'approve' if a in ('Approved','Completed','Closed','Published','Return','Reopen') else 'update')
    if k==6 and a=='Simulate':
        ws.reply(r,log)
        flash('Reply recorded locally. No email was sent.')
        return redirect(request.full_path+'#mail-'+str(i))
    if a in ('Edit','Credit note'):return ws.edit(k,r,a,require,unlocked,cents,log)
    if state=='Archived':abort(409)
    info=json.loads(r['details'])
    if k==6 and a=='Closed' and not (info.get('Closure evidence') or info.get('Acknowledgement') or g.q('select 1 from attachment where entity=? and id=?',(g.e,i)).fetchone()):abort(400,'Closure evidence required')
    if k==7 and a=='Filed' and not (info.get('Filed date') and (info.get('Filing reference') or info.get('Acknowledgement'))):abort(400,'Filing evidence required')
    if k==8 and a=='Closed' and not info.get('Resolution'):abort(400,'Resolution required')
    if a=='Record':
        if k not in (3,4) or state!='Approved':abort(409)
        v=cents(f['value'])
        dt=day(f['date'])
        unlocked(dt)
        if v<=0 or v>r['amount']-r['paid'] or dt<r['day'] or not f['reference'].strip():abort(400)
        g.q('insert into settlement values(?,?,?,?,?)',(g.e,i,f['reference'].strip(),v,dt))
        a+=' '+f['reference']+' INR '+money(v)
    elif a=='Update':
        if f['owner'] not in staff or state in ('Published','Archived'):abort(400)
        owner=f['owner']
        attach(i,r['version']+1)
        a+=' '+f['comment']
    elif a=='Return' and state=='Submitted':
        if maker==g.u:abort(403)
        state=steps[0]
    elif a=='Reopen' and k in (6,8) and state=='Closed':state=steps[0]
    elif k==2 and a=='Blocked' and state in steps[:2]: state=a
    elif k==2 and state=='Blocked' and a=='In progress':state=a
    elif state in steps and steps[steps.index(state)+1:][:1]==[a]:
        if a=='Submitted':maker=g.u
        if a in ('Approved','Completed','Closed') and (g.u==maker or g.q("select 1 from event where id=? and user=? and action in ('Create','Submitted')",(i,g.u)).fetchone()):abort(403)
        state=a
    else:abort(409)
    g.q('update item set owner=?,maker=?,state=?,version=version+1 where id=? and entity=?',(owner,maker,state,i,g.e))
    log(i,a)

@app.errorhandler(sqlite3.IntegrityError)
def duplicate(err):return 'Conflict. Check duplicate references and linked records. Go back to correct.',409
@app.errorhandler(ValueError)
def invalid(err):return 'Invalid date or number. Go back to correct.',400

@app.route('/',methods=['GET','POST'])
def main():
    args=request.args
    k=int(args.get('k',0))
    entities=[r[0] for r in g.q("select entity from grants where user=? and module=0 and action='read'",(g.u,))]
    if not entities:return render_template('denied.html'),403
    g.e=args.get('e',entities[0])
    g.scope=entities if g.e=='All' else [g.e]
    require(0)
    require(k)
    if g.e=='All':
        require(0,'consolidate')
        if k or request.method!='GET':abort(403)
    staff=[r[0] for r in g.q("select user from grants where entity=? and module=? and action='update'",(g.e,k))]
    if request.method=='POST':
        response=mutate(k,staff)
        if response:return response
        flash('Saved to the demo register.')
        return redirect(request.full_path)
    today=date.today()
    fy=int(args.get('fy') or today.year-(today.month<4))
    q=int(args.get('q') or 0)
    start=date(fy,4,1)
    end=date(fy+1,4,1)
    if q:
        start=date(fy+(q==4),[4,7,10,1][q-1],1) if 1<=q<=4 else abort(400)
        end=date(start.year+(start.month==10),start.month+3 if start.month!=10 else 1,1)
    if args.get('m'):
        start=date.fromisoformat(args['m']+'-01')
        end=(start+timedelta(days=32)).replace(day=1)
    lo=day(args['from']) if args.get('from') else str(start)
    hi=day(args['to']) if args.get('to') else str(end-timedelta(days=1))
    if lo>hi:abort(400)
    if args.get('file'):
        i=int(args['file'])
        if record(i)['kind']!=k:abort(403)
        f=g.q('select * from attachment where entity=? and id=? and v=?',(g.e,i,args['v'])).fetchone()
        if not f:abort(404)
        if args.get('preview'):
            suffix=Path(f['name']).suffix.lower()
            log(i,'Preview '+args['v'])
            if suffix in ('.csv','.txt'):return f['body'],200,{'Content-Type':'text/plain; charset=utf-8'}
            if suffix in ('.png','.jpg','.pdf'):return send_file(io.BytesIO(f['body']),mimetype={'.png':'image/png','.jpg':'image/jpeg','.pdf':'application/pdf'}[suffix])
            abort(400)
        log(i,'Download '+args['v'])
        return send_file(io.BytesIO(f['body']),as_attachment=True,download_name=f['name'],mimetype='application/octet-stream')
    rows=[]
    cash=0
    for e in g.scope:
        rows.extend(dict(r) for r in g.q("""select i.*,coalesce((select sum(value) from settlement where id=i.id and day<=?),0)+coalesce((select sum(value) from credit where id=i.id and day<=?),0) paid
        from item i join grants a on a.entity=i.entity and a.user=? and a.action='read' and a.module=i.kind and ?>=0
        where i.entity=? and (?=0 or i.kind=?) and (i.day between ? and ? or (?=8 and i.day<? and i.state!='Closed')) order by i.due""",(hi,hi,g.u,k,e,k,k,lo,hi,k,lo)))
        if not k:
            cash+=sum(r[0] for r in g.q('select case when kind=4 then value else -value end from settlement s join item i on s.id=i.id where s.entity=? and s.day<=? and exists(select 1 from grants where user=? and entity=s.entity and module=i.kind and action=?)',(e,hi,g.u,'read')))
    invoice_scope=args.get('scope') if k in (3,4) and args.get('scope') in ('open','approved') else None
    if invoice_scope:
        rows=[r for r in rows if r['state']=='Approved' and (invoice_scope=='approved' or r['amount']>r['paid'])]
        invoice_total=sum(r['amount']-(r['paid'] if invoice_scope=='open' else 0) for r in rows)
    if args.get('export'):
        require(k,'export')
        if not 1<=k<=8:abort(403)
        out=io.StringIO()
        writer=csv.writer(out)
        writer.writerow(['ID','Reference','Title','Date','Due','Owner','Stage','INR','Settled incl. credit INR'])
        for r in rows:
            writer.writerow([r['id'],"'"+r['ref'],"'"+r['title'],r['day'],r['due'],r['owner'],r['state'],money(r['amount']),money(r['paid'])])
        log(None,'Export '+modules[k])
        return out.getvalue(),200,{'Content-Type':'text/csv','Content-Disposition':'attachment; filename=register.csv'}
    history=list(g.q('select v.* from event v where v.entity=? and (v.id is null or exists(select 1 from item i join grants a on a.entity=i.entity and a.module=i.kind and a.user=? and a.action="read" where i.entity=v.entity and i.id=v.id)) order by seq desc',(g.e,g.u))) if k==9 else []
    metrics={}
    trend={}
    for j,label in [(4,'Revenue'),(3,'Expenses')]:
        approved=[r for r in rows if r['kind']==j and r['state']=='Approved']
        metrics[label]=sum(r['amount'] for r in approved)
        metrics[modules[j]]=sum(r['amount']-r['paid'] for r in approved)
        for r in approved:
            month=r['day'][:7]
            trend[month]=trend.get(month,0)+r['amount']*(1 if j==4 else -1)
    metrics.update({'Net result':metrics['Revenue']-metrics['Expenses'],'Cash balance':cash})
    for r in rows:
        r['info']=json.loads(r['details'])
        st=r['state']
        steps=flows[r['kind']].split('>')
        r['next']=steps[steps.index(st)+1:][:1] if st in steps else ['In progress']
        r['open']=st not in ('Published','Completed','Archived','Closed','Filed') and not(st=='Approved' and r['paid']==r['amount'])
        r['late']=r['open'] and r['due']<str(today)
        if k:
            for name,sql in [('files','select name,v from attachment'),('payments','select * from settlement'),('events','select stamp,user,action from event')]:
                r[name]=list(g.q(sql+' where entity=? and id=?',(g.e,r['id'])))
    if k==5 and args.get('folder'):
        prefix=args['folder'].strip('/')+'/'
        selected=[r for r in rows if (r['info'].get('Folder','General')+'/').startswith(prefix)]
    report=ws.report(k,rows,lo,hi,fy,require)
    if not isinstance(report,dict):return report
    if k==5 and args.get('folder'):rows=selected
    bank_totals=None
    if k in (0,1) and (can(1) or can(1,'summary')):
        import mis_reports
        bank_rows=mis_reports.fetch(date.fromisoformat(lo),None,{},hi)
        if bank_rows:bank_totals=mis_reports.totals(bank_rows)
    ledgerTotals={c:sum(r['amount'] for r in rows if r['state']=='Published' and r['info'].get('Category')==c) for c in ['Income','Expense','Cash in','Cash out']}
    def link(**kw):
        from flask import url_for
        return url_for('main',**{**args.to_dict(),**kw})
    return render_template('index.html',**locals(),ws=ws,modules=modules,fields=fields,can=can,locks=list(g.q('select month from locks where entity=?',(g.e,))))

intake.register(sys.modules[__name__])
backend.install(sys.modules[__name__])

if __name__=='__main__':
    init()
    app.run(host='127.0.0.1',port=5188)


