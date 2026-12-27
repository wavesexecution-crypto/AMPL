"""Local operator controls. Credentials stay in the Windows profile."""
import argparse,json,os,sys,time
from urllib.parse import urlsplit
from contextlib import closing
from datetime import datetime
import mailer as m

def store(cfg):
    m.CONFIG.parent.mkdir(exist_ok=True)
    tmp=m.CONFIG.with_suffix('.tmp')
    tmp.write_text(json.dumps(cfg,indent=2),encoding='utf8')
    tmp.replace(m.CONFIG)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['status','setup','test','access','reminders','pause','review','retry','resolve'],nargs='?',default='status')
    parser.add_argument('value',nargs='?')
    args=parser.parse_args()
    action=args.action
    cfg=m.settings()
    if action=='setup':
        admin=input('Administrator work email: ').strip().lower()
        if not m.work(admin):sys.exit('Use an @amplcapital.com address.')
        url=input('Dashboard HTTPS origin (blank for local pilot): ').strip().rstrip('/')
        if url:
            parsed=urlsplit(url)
            if parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.path or parsed.query or parsed.fragment:sys.exit('Invalid HTTPS origin.')
        cfg=dict(admin=admin,url=url,access=False,reminders=False)
        store(cfg)
    if action=='test':
        if not cfg.get('admin'):sys.exit('Run setup first.')
        if input('Send one labelled test to '+cfg['admin']+'? Type SEND: ')!='SEND':return
        m.deliver(cfg['admin'],dict(type='test'))
        print('Accepted by Microsoft. Confirm inbox receipt before enabling delivery.')
        return
    if action=='access':
        if not m.work(cfg.get('admin','')):sys.exit('Run setup first.')
        if input('Confirm IT permission and test receipt. Type ENABLE to start account emails: ')!='ENABLE':return
        cfg['access']=True
        store(cfg)
    if action=='pause':
        cfg.update(access=False,reminders=False)
        store(cfg)
    if action in ('review','resolve','retry'):
        with closing(m.accounts.database()) as db,db:
            m.schema(db)
            if action=='review':
                for row in db.execute("SELECT rowid,kind,recipient,state,attempts,reason,updated FROM outbox WHERE state IN ('review','failed')"):
                    print(*row[:-1],m.health.stamp(row[-1]))
                return
            if not args.value or not args.value.isdigit():sys.exit('Supply the row number from review.')
            if action=='retry' and input('After checking Sent Items for duplicates, type RETRY: ')!='RETRY':return
            state='queued' if action=='retry' else 'resolved'
            print('Updated:',db.execute("UPDATE outbox SET state=?,attempts=0,updated=?,next_try=? WHERE rowid=? AND state IN ('review','failed')",(state,time.time(),time.time(),args.value)).rowcount)
        return
    print('From:',m.SENDER,'| Admin:',cfg.get('admin') or 'pending')
    print('Account mail:',m.enabled(),'| Reminders:',cfg.get('reminders',False))
    print('App:',os.getenv('AMPL_MAIL_CLIENT_ID') or m.graph.CLIENT)
    with closing(m.accounts.database()) as db:
        users=db.execute('SELECT count(*) FROM employees WHERE approved=1').fetchone()[0]
        print('Approved recipients:',users)
        m.schema(db)
        print('Queue:',db.execute("SELECT state,count(*) FROM outbox WHERE kind!='scan' GROUP BY state").fetchall())
    if action in ('status','reminders'):
        year,tasks=m.calendar()
        today=datetime.now(m.health.IST).date()
        active=m.due(tasks,today)
        print('Cycle:',year,'| Eligible tasks today:',len(active),'| Overdue:',sum(t['due']<today.isoformat() for t in active.values()),'| Potential messages:',users*len(active))
    if action=='reminders':
        if not m.enabled() or users!=2:sys.exit('Enable access mail and approve both recipients first.')
        if input('Check historical filings first. Type ENABLE to start daily reminders: ')!='ENABLE':return
        cfg['reminders']=True
        store(cfg)
        print('Reminders enabled. First scan after 09:00 IST, including today.')
if __name__=='__main__':
    try:main()
    except Exception as exc:sys.exit('Mail operation failed: '+type(exc).__name__+' '+str(getattr(getattr(exc,'response',None),'status_code','')))
