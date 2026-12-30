"""Local operational state. Never persist request bodies, URLs, tokens or exception messages."""
from pathlib import Path
import sqlite3,time,traceback,html
from datetime import datetime,timezone,timedelta
from contextlib import closing
ROOT=Path(__file__).resolve().parent
DB=ROOT/'private'/'health.sqlite3'
REPORT=ROOT/'private'/'System-health.html'
IST=timezone(timedelta(hours=5,minutes=30))
def stamp(t):
    return datetime.fromtimestamp(t,IST).strftime('%d %b %Y %H:%M:%S IST')

def connect():
    DB.parent.mkdir(exist_ok=True)
    db=sqlite3.connect(DB,timeout=3)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS state(component TEXT PRIMARY KEY,status TEXT,detail TEXT,checked INTEGER,since INTEGER);
    CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,ts INTEGER,component TEXT,status TEXT,detail TEXT);
    """)
    return db

def record(component,status,detail):
    now=int(time.time())
    with closing(connect()) as db,db:
        db.execute('BEGIN IMMEDIATE')
        previous=db.execute('SELECT status,since FROM state WHERE component=?',(component,)).fetchone()
        changed=not previous or previous[0]!=status
        since=now if changed else previous[1]
        db.execute('REPLACE INTO state VALUES(?,?,?,?,?)',(component,status,detail,now,since))
        if changed and (previous or status=='Failed'):
            text=detail
            if previous and previous[0]=='Failed' and status=='OK':
                text='Recovered after '+str(now-previous[1])+'s. '+detail
            db.execute('INSERT INTO events(ts,component,status,detail) VALUES(?,?,?,?)',(now,component,status,text))
            db.execute('DELETE FROM events WHERE id <= (SELECT MAX(id)-2000 FROM events)')

def observe(component,exc=None):
    try:
        if exc is None:
            record(component,'OK','Last operation succeeded')
        else:
            frames=[f for f in traceback.extract_tb(exc.__traceback__) if Path(f.filename).resolve().is_relative_to(ROOT)]
            where=Path(frames[-1].filename).name+' line '+str(frames[-1].lineno) if frames else 'request'
            record(component,'Failed',type(exc).__name__+' at '+where)
    except (OSError,sqlite3.Error):pass

def snapshot():
    with closing(connect()) as db:
        rows=db.execute('SELECT component,status,detail,checked FROM state ORDER BY component').fetchall()
        events=db.execute('SELECT component,status,detail,ts FROM events ORDER BY id DESC LIMIT 50').fetchall()
    return rows,events

def report():
    rows,events=snapshot()
    def table(data):
        return ''.join('<tr><td>'+html.escape(c)+'</td><td class="'+s+'">'+s+'</td><td>'+html.escape(d)+'</td><td>'+stamp(t)+'</td></tr>' for c,s,d,t in data)
    last=next((t for c,s,d,t in rows if c=='Watchdog'),0)
    return """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="refresh" content="30"><title>AMPL | System health</title>
    <style>body{margin:4% auto;padding:0 4%;max-width:1100px;background:#f2f8f7;font:15px/1.5 Segoe UI,Arial;color:#104441}table{border-collapse:collapse;width:100%;background:white}td,th{padding:12px;text-align:left;border-bottom:1px solid #daeae6}th{background:#def0ec}div{overflow:auto}.OK{color:#007456}.Failed,#stale{color:#b52323}.Pending{color:#875700}td:nth-child(2){font-weight:bold}</style>
    <b>AMPL CAPITAL &nbsp; / &nbsp; COMPLIANCE</b><h1>System health</h1><strong id="stale"></strong>
    <p>Local monitoring · All times in India · Refreshes every 30 seconds</p>
    <div><table><tr><th>Component</th><th>Status</th><th>Latest check</th><th>Checked at</th></tr>"""+table(rows)+"""</table></div>
    <h2>Incident history</h2><div><table><tr><th>Component</th><th>Status</th><th>Details</th><th>Detected at</th></tr>"""+table(events)+"""</table></div>
    <p>Shows the last 50 changes. Search, email and calendar operations update when used. A successful read does not verify writes.</p>
    <script>if(Date.now()/1000-"""+str(last)+""">100)document.getElementById('stale').textContent='Watchdog heartbeat missing. Check the local monitor.'</script></html>"""
