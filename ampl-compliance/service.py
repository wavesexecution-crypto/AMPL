from database import connect
from psycopg.types.json import Jsonb
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from datetime import datetime,timezone,timedelta
import json
def sync(c,data):
 year=int(data['year'])
 if not 2026<=year<=datetime.now(timezone(timedelta(hours=5,minutes=30))).year:raise ValueError()
 if 'tasks' in data:
  tasks=data['tasks']
  assert isinstance(tasks,list) and all(isinstance(t,dict) and isinstance(t.get('name'),str) for t in tasks)
  if data['revision']==0:
   row=c.execute('insert into ampl_compliance.cycles(cycle,tasks) values(%s,%s) on conflict do nothing returning revision',(year,Jsonb(tasks))).fetchone()
  else:
   row=c.execute('update ampl_compliance.cycles set tasks=%s,revision=revision+1,updated_at=now() where cycle=%s and revision=%s returning revision',(Jsonb(tasks),year,data['revision'])).fetchone()
  return {'revision':row[0]} if row else {'conflict':True}
 row=c.execute('select revision,tasks from ampl_compliance.cycles where cycle=%s',(year,)).fetchone()
 if row:return dict(revision=row[0],tasks=row[1])
 return dict(revision=0,tasks=c.execute('select ampl_compliance.fresh_tasks(%s)',(year,)).fetchone()[0])
if __name__=='__main__':raise SystemExit('Use Dashboard.cmd for authenticated access.')
