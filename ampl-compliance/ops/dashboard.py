from pathlib import Path
import sys
from flask import Flask, request, g, redirect, send_from_directory, abort, make_response
import accounts, health
ROOT=Path(__file__).resolve().parent
sys.path[:0]=[str(ROOT/'calendar-service'),str(ROOT/'search-service')]
from service import connect,sync
from server import api,preview,original,Problem

import employee_auth, mailer, threading
app=Flask(__name__,static_folder=None)
app.config['MAX_CONTENT_LENGTH']=2000000
origin='http://127.0.0.1:8800'
cookie='ampl_session'
@app.before_request
def gate():
    if request.host!='127.0.0.1:8800':abort(403)
    if request.method=='POST' and (request.headers.get('Origin')!=origin or not request.is_json):abort(403)
    g.token=request.cookies.get(cookie,'')
    g.name,g.label=accounts.user(g.token) or (None,None)
    if request.endpoint in ('assets','login_page','login','code_request'):return
    if not g.name:
        if request.path.startswith('/api/'):abort(401)
        return redirect('/login')
    g.home='/admin.html' if g.name in ('admin','pilot-admin') else '/'
    if request.method=='POST' and request.headers.get('X-Account')!=g.name:abort(403)

@app.errorhandler(500)
def unexpected(error):
    health.observe('Backend / '+(request.endpoint or 'unknown'),error.original_exception or error)
    return {'error':'Internal service error'},500

@app.post('/api/client-error')
def client_error():
    view='Administrator' if g.name in ('admin','pilot-admin') else 'Employee'
    data=request.get_json()
    if not isinstance(data,dict):abort(400)
    area=data.get('area')
    if area not in ('tasks','documents'):abort(400)
    health.record(view+' UI / '+area,'Failed','Unhandled browser error')
    return {'ok':True}

@app.after_request
def headers(response):
    response.headers.update({'Cache-Control':'private, no-store','X-Frame-Options':'DENY',
      'X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer',
      'Content-Security-Policy':"frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
    return response

@app.get('/assets/<path:file>')
def assets(file):return send_from_directory(ROOT/'public/assets',file)
@app.get('/login')
def login_page():
    if g.name:return redirect('/admin.html' if g.name in ('admin','pilot-admin') else '/')
    return send_from_directory(ROOT,'login.html')
@app.post('/api/code')
def code_request():
    data=request.get_json()
    if not isinstance(data,dict):abort(400)
    return employee_auth.issue(str(data.get('email','')),str(data.get('label','')))
@app.post('/api/login')
def login():
    data=request.get_json()
    if not isinstance(data,dict):abort(400)
    name=str(data.get('name',''))
    if name=='pilot':
        access=accounts.redeem(str(data.get('invitation','')))
        if not access:return {'error':'Expired invitation'},401
        name,token=access
    elif name=='employee':
        verified=employee_auth.verify(str(data.get('ticket','')),str(data.get('code','')))
        if not verified:return {'error':'Code invalid or expired. Request a new code if needed.'},401
        name,token=verified
        if not token:return {'pending':True}
    else:
        if name=='admin' and data.get('setup'):
            try:accounts.set_password(name,str(data.get('password','')),str(data['setup']))
            except ValueError as err:return {'error':str(err)},400
        token=accounts.login(name,str(data.get('password','')))
    if not token:return {'error':'Check your account and password. After six failed attempts, wait five minutes.'},401
    if g.token:accounts.logout(g.token)
    response=make_response({'home':'/admin.html' if name in ('admin','pilot-admin') else '/'})
    response.set_cookie(cookie,token,httponly=True,samesite='Strict',max_age=28800)
    return response
@app.post('/api/logout')
def logout():
    accounts.logout(g.token)
    response=make_response({'ok':True})
    response.delete_cookie(cookie)
    return response
@app.post('/api/employees')
def employees():
    if g.name!='admin':abort(403)
    data=request.get_json()
    if not isinstance(data,dict):abort(400)
    with accounts.database() as db:
        db.execute('BEGIN IMMEDIATE')
        uid=data.get('id')
        if data.get('action')=='approve':
            if db.execute('SELECT count(*) FROM employees WHERE approved=1').fetchone()[0]>=2:
                return {'error':'Two employees already have access.'},409
            if not db.execute('UPDATE employees SET approved=1 WHERE id=? AND approved=0',(uid,)).rowcount:
                return {'error':'This request has already been handled.'},409
            mailer.decision(db,uid,'approved')
        elif data.get('action')=='decline':
            if db.execute('SELECT 1 FROM employees WHERE id=? AND approved=0',(uid,)).fetchone():
                mailer.decision(db,uid,'declined')
            if not db.execute('DELETE FROM employees WHERE id=? AND approved=0',(uid,)).rowcount:
                return {'error':'This request has already been handled.'},409
        elif data.get('action')=='remove':
            db.execute('DELETE FROM employees WHERE id=?',(uid,))
            db.execute('DELETE FROM sessions WHERE name=?',(uid,))
        rows=db.execute('SELECT id,label,email,approved FROM employees ORDER BY approved DESC,label').fetchall()
    if data.get('action'):mailer.wake.set()
    return {'employees':rows}
@app.get('/api/session')
def session():return {'name':g.name,'label':g.label}
@app.post('/api/calendar')
def calendar():
    data=request.get_json()
    if not isinstance(data,dict):abort(400)
    if g.name in ('admin','pilot-admin') and set(data)!={'year'}:abort(403)
    operation='Calendar save' if 'tasks' in data else 'Calendar load'
    try:
        with connect() as db:result=sync(db,data)
        health.observe(operation)
        return result
    except (KeyError,ValueError,TypeError,AssertionError):return {'error':True},400
    except Exception as exc:
        health.observe(operation,exc)
        return {'error':True},503
@app.get('/api/onedrive/<item>')
def open_original(item):
    if len(item)>256:abort(400)
    try:return redirect(original(item))
    except Exception:return 'Unable to open this file. Refresh the Compliance search and try again.',404

@app.post('/api/preview')
def file_preview():
    data=request.get_json()
    if not isinstance(data,dict) or not isinstance(data.get('id'),str) or len(data['id'])>256:abort(400)
    try:
        body,mime=preview(data['id'])
        health.observe("Document preview")
        response=make_response(body)
        response.headers['Content-Type']=mime
        return response
    except Exception as exc:
        if not isinstance(exc,Problem) or str(exc) not in ('Unsupported format.','Size limit reached.'):
            health.observe('Document preview',exc)
        return {'error':'Preview unavailable. Check the file type, size and library connection.'},422

@app.post('/api/<any(status,search):action>')
def documents(action):
    if (request.content_length or 0)>4096:abort(413)
    try:
        result=api('/'+action,request.get_json())
        health.observe('OneDrive search')
        return result
    except Exception as exc:
        if isinstance(exc,Problem) and str(exc).startswith('Shared library setup pending'):
            return {'error':'Shared library setup pending. Contact the dashboard operator.'}
        health.observe('OneDrive search',exc)
        return {'error':'Shared library unavailable. Ask your dashboard operator to check the connection.'}
@app.get('/')
@app.get('/<path:file>')
def dashboard(file='index.html'):
    if file in ('admin.html','index.html'):
        if (file=='admin.html')!=(g.name in ('admin','pilot-admin')):return redirect(g.home)
        html=(ROOT/'public'/file).read_text(encoding='utf-8-sig')
        if g.name=='pilot-admin':html=html.replace('Aditya V Kanoria','Amey - Pilot')
        return html.replace('</head>',f'<script src="/session.js" data-user="{g.name}"></script></head>')
    if file=='session.js':return send_from_directory(ROOT,file)
    if file in ('auth.html','email-preview.html') or (file.startswith(('js/','css/')) and '..' not in file and chr(92) not in file):
        return send_from_directory(ROOT/'public',file)
    abort(404)
if __name__=='__main__':
    from waitress import create_server
    http=create_server(app,host='127.0.0.1',port=8800,threads=8)
    threading.Thread(target=mailer.run,name='mail-worker',daemon=True).start()
    http.run()
