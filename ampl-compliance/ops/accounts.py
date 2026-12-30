from pathlib import Path
import sqlite3, secrets, hashlib, time
from werkzeug.security import generate_password_hash, check_password_hash

USERS = {'admin':'Aditya V Kanoria'}
DB = Path(__file__).resolve().parent / 'private' / 'accounts.sqlite3'
def database():
    DB.parent.mkdir(exist_ok=True)
    db=sqlite3.connect(DB,timeout=10)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS invitations(hash TEXT PRIMARY KEY, role TEXT, label TEXT, expires INTEGER);
    CREATE TABLE IF NOT EXISTS setup(hash TEXT PRIMARY KEY, expires INTEGER);
    CREATE TABLE IF NOT EXISTS employees(id TEXT PRIMARY KEY,email TEXT UNIQUE,label TEXT,approved INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY, password TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS sessions(digest TEXT PRIMARY KEY, name TEXT, label TEXT, expires INTEGER);
    CREATE TABLE IF NOT EXISTS attempts(name TEXT, stamp INTEGER);
    """)
    return db

def set_password(name,password,code):
    if name!="admin" or not 12<=len(password)<=256 or not password.strip():
        raise ValueError('Use 12 to 256 characters.')
    with database() as db:
        if not db.execute('SELECT 1 FROM setup WHERE hash=? AND expires>?',(digest(code),time.time())).fetchone():
            raise ValueError('Invalid or expired setup code.')
    hashed=generate_password_hash(password,method='scrypt:32768:8:1')
    with database() as db:
        if not db.execute('DELETE FROM setup WHERE hash=? AND expires>?',(digest(code),time.time())).rowcount:
            raise ValueError('Invalid or expired setup code.')
        db.execute('REPLACE INTO users VALUES(?,?)',(name,hashed))
        db.execute('DELETE FROM sessions WHERE name=?',(name,))
        db.execute('DELETE FROM attempts WHERE name=?',(name,))

def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()

def login(name,password):
    if name!="admin" or len(password)>256:return None
    now=int(time.time())
    with database() as db:
        db.execute('DELETE FROM attempts WHERE stamp<=?',(now-300,))
        db.execute('DELETE FROM sessions WHERE expires<=?',(now,))
        if db.execute('SELECT count(*) FROM attempts WHERE name=?',(name,)).fetchone()[0]>=6:
            return None
        record=db.execute('SELECT password FROM users WHERE name=?',(name,)).fetchone()
        if not record or not check_password_hash(record[0],password):
            db.execute('INSERT INTO attempts VALUES(?,?)',(name,now))
            return None
        db.execute('DELETE FROM attempts WHERE name=?',(name,))
        token=secrets.token_urlsafe(32)
        db.execute('INSERT INTO sessions VALUES(?,?,?,?)',(digest(token),name,USERS[name],now+28800))
        return token

def employee_session(email,label):
    token=secrets.token_urlsafe(32)
    with database() as db:
        db.execute('DELETE FROM sessions WHERE expires<=?',(time.time(),))
        db.execute('INSERT OR IGNORE INTO employees(id,email,label) VALUES(?,?,?)',(secrets.token_hex(12),email,label))
        name,label,approved=db.execute('SELECT id,label,approved FROM employees WHERE email=?',(email,)).fetchone()
        if not approved:return name,None
        db.execute('INSERT INTO sessions VALUES(?,?,?,?)',(digest(token),name,label,time.time()+28800))
    return name,token

def user(token):
    if not token:return None
    with database() as db:
        row=db.execute('SELECT name,label FROM sessions WHERE digest=? AND expires>?',(digest(token),time.time())).fetchone()
        return row

def logout(token):
    with database() as db:
        db.execute('DELETE FROM sessions WHERE digest=?',(digest(token),))

def setup_code():
    code=secrets.token_urlsafe(18)
    with database() as db:
        db.execute('DELETE FROM setup')
        db.execute('INSERT INTO setup VALUES(?,?)',(digest(code),time.time()+900))
    return code

if __name__=='__main__':
    import tkinter as tk
    from tkinter import ttk
    root=tk.Tk()
    root.title('AMPL Compliance | Administrator setup')
    panel=ttk.Frame(root,padding=24)
    panel.pack()
    ttk.Label(panel,text='Aditya V Kanoria',font=('Segoe UI',16,'bold')).pack(anchor='w')
    ttk.Label(panel,text='Private setup or reset code. Valid once for 15 minutes.').pack(pady=12)
    value=tk.StringVar(value=setup_code())
    ttk.Entry(panel,textvariable=value,state='readonly',width=36,font=('Consolas',12)).pack()
    ttk.Label(panel,text='Open Administrator > Set or reset password at 127.0.0.1:8800').pack(pady=12)
    ttk.Button(panel,text='Close',command=root.destroy).pack()
    root.mainloop()

# The trusted local Windows operator can provision a time-limited pilot seat.
def invite(role,label):
    if role not in ('pilot-admin','pilot-employee'):raise ValueError()
    code=secrets.token_urlsafe(32)
    with database() as db:
        db.execute('DELETE FROM invitations WHERE role=? OR expires<=?',(role,time.time()))
        db.execute('INSERT INTO invitations VALUES(?,?,?,?)',(digest(code),role,label,time.time()+60))
    return code

def redeem(code):
    with database() as db:
        row=db.execute('DELETE FROM invitations WHERE hash=? AND expires>? RETURNING role,label',(digest(code),time.time())).fetchone()
        if not row:return None
        name,label=row
        token=secrets.token_urlsafe(32)
        db.execute('DELETE FROM sessions WHERE name=?',(name,))
        db.execute('INSERT INTO sessions VALUES(?,?,?,?)',(digest(token),name,label,time.time()+7200))
        return name,token
