"""Independent Windows watchdog. Run alongside Dashboard.cmd."""
from pathlib import Path
import sys,time,sqlite3,threading,os
import socket,subprocess
import win32api,win32event,requests
import health
from contextlib import closing
sys.path.insert(0,str(health.ROOT/'calendar-service'))

def alert(text):
    def popup():
        import pythoncom,win32com.client
        pythoncom.CoInitialize()
        try:win32com.client.Dispatch('WScript.Shell').Popup(text,25,'AMPL Compliance | System health',48)
        finally:pythoncom.CoUninitialize()
    threading.Thread(target=popup,daemon=True).start()

def backend():
    r=requests.get('http://127.0.0.1:8800/login',timeout=5,allow_redirects=False)
    if r.status_code!=200 or 'AMPL Compliance' not in r.text:raise RuntimeError()
    return 'Login page responding'

def accounts():
    path=health.DB.with_name('accounts.sqlite3')
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=3)) as db:
        for table in ['users','sessions','employees']:db.execute('SELECT 1 FROM '+table+' LIMIT 1')
    return 'Local account tables readable'

def neon():
    import database
    with database.connect() as db:
        db.execute("SET LOCAL statement_timeout='6s'")
        row=db.execute('SELECT cycle,jsonb_array_length(tasks) FROM ampl_compliance.cycles ORDER BY cycle DESC LIMIT 1').fetchone()
        if not row:raise RuntimeError()
        return f'Latest saved year {row[0]} · {row[1]} tasks read'

def probe(name,fn):
    try:health.record(name,'OK',fn())
    except Exception as exc:health.observe(name,exc)

class Recovery:
    def __init__(self,port=8800,script=None):
        self.port=port
        self.script=script or health.ROOT/'dashboard.py'
        self.child=None
        self.attempts=[]
        self.paused=False

    def check(self,probe_fn):
        try:
            detail=probe_fn()
        except Exception as exc:
            health.observe('Dashboard server',exc)
        else:
            health.record('Dashboard server','OK',detail)
            if self.attempts:
                health.record('Automatic restart','OK','Server responding')
            self.paused=False
            return
        if self.paused or (health.DB.parent/'pause-restart').exists():return
        if self.child is not None and self.child.poll() is None:return
        # A slow service or a busy port must never be killed or duplicated.
        with socket.socket() as test:
            try:test.bind(('127.0.0.1',self.port))
            except OSError:return
        now=time.monotonic()
        self.attempts=[t for t in self.attempts if now-t<600]
        if len(self.attempts)>=3:
            self.paused=True
            health.record('Automatic restart','Failed','Three starts in ten minutes. Start Dashboard.cmd manually after repair.')
            return
        self.attempts.append(now)
        health.record('Automatic restart','Pending','Starting dashboard.py')
        try:
            self.child=subprocess.Popen([sys.executable,str(self.script)],cwd=health.ROOT,
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW)
            for _ in range(12):
                time.sleep(0.5)
                if self.child.poll() is not None:break
                try:detail=probe_fn()
                except Exception:continue
                health.record('Dashboard server','OK',detail)
                health.record('Automatic restart','OK','Restart confirmed by login check')
                return
            health.record('Automatic restart','Failed','Launch not confirmed. Check dashboard.py and dependencies.')
        except OSError as exc:health.observe('Automatic restart',exc)

def loop():
    mutex=win32event.CreateMutex(None,False,'Local\\AMPLComplianceWatchdog')
    if win32api.GetLastError()==183:return
    time.sleep(5)  # Let Dashboard.cmd finish its initial startup.
    recovery=Recovery()
    next_db=0
    with closing(health.connect()) as db:last=db.execute('SELECT coalesce(max(id),0) FROM events').fetchone()[0]
    while True:
        try:
            recovery.check(backend)
            probe('Account database',accounts)
            if recovery.paused:
                health.record('Automatic restart','Failed','Restart limit reached. Start Dashboard.cmd manually after repair.')
            if time.monotonic()>=next_db:
                probe('Neon database',neon)
                next_db=time.monotonic()+600
            profile=Path(os.environ['LOCALAPPDATA'])/'AMPLCompliance'
            for name,ready in [('OneDrive search',(profile/'signin.dpapi').exists()),]:
                rows,_=health.snapshot()
                if not any(r[0]==name and r[1]!='Pending' for r in rows):
                    health.record(name,'Pending','Awaiting first operation' if ready else 'Setup required')
            heartbeat=next((r[3] for r in rows if r[0]=='Mail worker'),0)
            if heartbeat:
                stale=time.time()-heartbeat>450
                health.record('Mail heartbeat','Failed' if stale else 'OK','Worker overdue' if stale else 'Worker responding')
            health.record('Watchdog','OK','Running · server checks every 30s')
            temp=health.REPORT.with_suffix('.tmp')
            temp.write_text(health.report(),encoding='utf8')
            temp.replace(health.REPORT)
            with closing(health.connect()) as db:
                updates=db.execute('SELECT id,ts,component,status,detail FROM events WHERE id>? ORDER BY id',(last,)).fetchall()
            for i,t,c,s,d in updates:
                if s=='Failed' or d.startswith('Recovered'):alert(health.stamp(t)+'\n'+c+' · '+s+'\n'+d)
                last=i
        except Exception as exc:
            alert('Watchdog check failed: '+type(exc).__name__)
        time.sleep(30)

if __name__=='__main__':loop()
