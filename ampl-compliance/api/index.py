from flask import Flask,request,redirect,abort,g,make_response,send_from_directory
from werkzeug.security import generate_password_hash,check_password_hash
from pathlib import Path
import hashlib,secrets,re,os
from database import connect
from service import sync
from server import original,preview,api

app=Flask(__name__,static_folder=None)
app.config['MAX_CONTENT_LENGTH']=1024*1024
ROOT=Path(__file__).resolve().parents[1]
COOKIE='__Host-ampl'
def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()

@app.after_request
def secure(r):
    r.headers.update({'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff',
        'Referrer-Policy':'no-referrer','Content-Security-Policy':"frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
    return r

@app.before_request
def guard():
    if request.method=='POST':
        if request.headers.get('Origin')!='https://'+request.host or not request.is_json:abort(403)
        if not isinstance(request.get_json(),dict):abort(400)
    if request.path in ('/login','/api/code','/api/login'):return
    g.digest=digest(request.cookies.get(COOKIE,''))
    row=None
    if COOKIE in request.cookies:
        with connect() as db:
            row=db.execute('select name,label from ampl_compliance.hosted_sessions where digest=%s and expires>now()',(g.digest,)).fetchone()
    if not row:
        if request.path.startswith('/api/'):abort(401)
        return redirect('/login')
    g.name,g.label=row
    if request.method=='POST' and request.headers.get('X-Account')!=g.name:abort(403)

@app.get('/login')
def login_page():
    return send_from_directory(ROOT/'views','login.html')

@app.get('/')
@app.get('/index.html')
@app.get('/admin.html')
def home():
    admin=g.name=='admin'
    if admin!=(request.path=='/admin.html'):return redirect('/admin.html' if admin else '/')
    html=(ROOT/'views'/('admin.html' if admin else 'index.html')).read_text(encoding='utf-8-sig')
    return html.replace('</head>',f'<script src="/session.js" data-user="{g.name}"></script></head>')

def start(db,name,label):
    token=secrets.token_urlsafe(32)
    db.execute('delete from ampl_compliance.hosted_sessions where expires<=now()')
    db.execute("insert into ampl_compliance.hosted_sessions values(%s,%s,%s,now()+interval '8 hours')",(digest(token),name,label))
    r=make_response({'home':'/admin.html' if name=='admin' else '/'})
    r.set_cookie(COOKIE,token,secure=True,httponly=True,samesite='Lax',max_age=28800)
    return r

@app.post('/api/code')
def code():
    from delivery import issue
    return issue(request.json)

@app.post('/api/login')
def login():
    d=request.json
    if d.get('name')=='employee':
        from delivery import verify
        return verify(d,start)
    pw=d.get('password')
    if d.get('name')!='admin' or not isinstance(pw,str) or not 12<=len(pw)<=256:return {'error':'Invalid sign-in.'},400
    with connect() as db:
        row=db.execute('select password,setup,until_ts>now(),blocked>now() from ampl_compliance.hosted_auth where id=1 for update').fetchone()
        if not row:return {'error':'Setup required.'},503
        stored,setup,valid,blocked=row
        if blocked:return {'error':'Try again in five minutes.'},429
        if d.get('setup'):
            if not setup or not valid or not secrets.compare_digest(setup,digest(str(d['setup']))):
                return {'error':'Invalid or expired setup code.'},401
            db.execute('update ampl_compliance.hosted_auth set password=%s,setup=null,until_ts=null',(generate_password_hash(pw),))
            db.execute("delete from ampl_compliance.hosted_sessions where name='admin'")
        elif not stored or not check_password_hash(stored,pw):
            if stored:
                db.execute("update ampl_compliance.hosted_auth set attempts=(attempts+1)%6,blocked=case when attempts>=5 then now()+interval '5 minutes' end")
            return {'error':'Check your password or set up your account.'},401
        db.execute('update ampl_compliance.hosted_auth set attempts=0,blocked=null')
        return start(db,'admin','Aditya V Kanoria')

@app.post('/api/logout')
def logout():
    with connect() as db:db.execute('delete from ampl_compliance.hosted_sessions where digest=%s',(g.digest,))
    r=make_response({'ok':True})
    r.delete_cookie(COOKIE,secure=True,httponly=True,samesite='Lax')
    return r

@app.get('/api/session')
def session():return dict(name=g.name,label=g.label)

@app.post('/api/client-error')
def client_error():
    app.logger.warning('Dashboard display error in %s','documents' if request.json.get('area')=='documents' else 'tasks')
    return {},200

@app.post('/api/employees')
def employees():
    if g.name!='admin':abort(403)
    uid,action=request.json.get('id'),request.json.get('action')
    with connect() as db:
        if action:
            db.execute('lock table ampl_compliance.hosted_employees in share row exclusive mode')
            if action=='approve':
                if db.execute('select count(*) from ampl_compliance.hosted_employees where approved').fetchone()[0]>=2:
                    return {'error':'Two employees already have access.'},409
                row=db.execute('update ampl_compliance.hosted_employees set approved=true where id=%s and not approved returning email',(uid,)).fetchone()
            elif action in ('decline','remove'):
                row=db.execute('delete from ampl_compliance.hosted_employees where id=%s and approved=%s returning email',(uid,action=='remove')).fetchone()
                if row:db.execute('delete from ampl_compliance.hosted_sessions where name=%s',(uid,))
            else:abort(400)
            if not row:return {'error':'Request already handled.'},409
        rows=db.execute('select id,label,email,approved from ampl_compliance.hosted_employees order by approved desc,label').fetchall()
    if action in ('approve','decline'):
        from delivery import notify
        notify(row[0],'Access approved' if action=='approve' else 'Access declined','Your dashboard request was '+action+'d.')
    return {'employees':rows}

@app.post('/api/calendar')
def calendar():
    data=request.json
    if g.name=='admin' and set(data)!={'year'}:abort(403)
    try:
        with connect() as db:return sync(db,data)
    except (KeyError,ValueError,TypeError,AssertionError):return {'error':True},400

@app.get('/api/onedrive/<item>')
def open_original(item):
    try:return redirect(original(item))
    except Exception:return 'Unable to open this file. Refresh the search and try again.',404

@app.post('/api/preview')
def file_preview():
    try:
        body,mime=preview(request.json['id'])
        if len(body)>4200000:return {'error':'Open the original in OneDrive.'},413
        return body,200,{'Content-Type':mime}
    except Exception:return {'error':'Preview unavailable.'},422

@app.post('/api/<any(status,search):action>')
def documents(action):
    if (request.content_length or 0)>4096:abort(413)
    try:return api('/'+action,request.json)
    except Exception as exc:
        app.logger.warning('Library request failed (%s)',type(exc).__name__)
        return {'error':'Shared library unavailable. Contact the dashboard operator.'}
