import server, seai_import as s, psycopg,os
from pathlib import Path
from datetime import timedelta
from unittest.mock import patch
from tempfile import TemporaryDirectory
from openpyxl import Workbook

def check():
 seed=next(Path('..').glob('INE*18.xlsx'))
 date,rows,total=s.read_bo(seed)
 print('raw',len(rows),total,flush=True)
 with psycopg.connect(os.environ['DATABASE_URL'],connect_timeout=10) as conn, conn.transaction(force_rollback=True), conn.cursor() as cur, TemporaryDirectory() as tmp:
  for table in ['shareholders','shareholder_holdings','shareholder_identifiers','private_groups','benpos_snapshots','source_files','shareholder_locations']:
   cur.execute(f'create temp table {table} (like public.{table} including defaults including indexes) on commit drop')
   cur.execute(f'insert into pg_temp.{table} select * from public.{table}')
  cur.execute('create temp table seai_accounts(account_key text primary key,canonical_norm text unique not null)')
  cur.execute('select shareholder_id,private_group from shareholder_holdings where private_group is not null')
  expected=dict(cur.fetchall())
  cur.execute("select canonical_norm,id from shareholders")
  ids=dict(cur.fetchall())
  def key(r):return s._norm_name(r[1])+'|BO_ROW:'+str(r[-1])
  members=[r for r in rows if ids[key(r)] in expected]
  print('saved members',len(members),flush=True)
  original=s.read_bo
  with patch.object(s,'read_bo',side_effect=lambda path:(date+timedelta(days=7),list(reversed(rows)),total) if path.name=='new.xlsx' else (date,rows,total)):
   file=Path(tmp)/'new.xlsx'
   file.write_bytes(b'isolated test')
   print(s.append_bo(cur,file),flush=True)
  cur.execute("select shareholder_id,private_group from shareholder_holdings join benpos_snapshots on snapshot_id=id where reporting_date>%s and private_group is not null",(date,))
  assert dict(cur.fetchall())==expected
  for i,subset in enumerate([members[1:],members],2):
   test=Path(tmp)/f'{i}.xlsx'
   w=Workbook()
   sheet=w.active
   sheet.append(['AMPL CAPITAL LIMITED'])
   sheet.append([(date+timedelta(days=7*i)).strftime('Benpos Report AS ON %d-%B-%Y')])
   sheet.append(['NAME','PAN','SOURCE','DP ID','Folio No','Shares Balance'])
   for account,name,pan,mode,shares,region,n in subset:
    sheet.append([name,pan,*account[:3],shares+1])
   sheet.append([None,'Total',None,None,None,sum(r[4]+1 for r in subset)])
   w.save(test)
   result=s.append_bo(cur,test)
   from contextlib import nullcontext
   with patch.object(server,'db_connect',side_effect=lambda:nullcontext(conn)):
    server._cache.clear()
    summary=server.db_overview()['overview']
    assert summary['newCount']==result['compare']['new']==len(summary['newInvestors'])
    assert summary['exitedCount']==result['compare']['exited']
    assert summary['matched']==result['compare']['matched']
    assert summary['privateHoldings']==sum(g['current'] for g in server.db_groups()['groups'])
    print('Overview matches SEAI Compare',summary['newCount'],summary['exitedCount'],flush=True)
   cur.execute("select shareholder_id,private_group from shareholder_holdings join benpos_snapshots on snapshot_id=id where reporting_date=%s",(date+timedelta(days=7*i),))
   assert dict(cur.fetchall())=={ids[key(r)]:expected[ids[key(r)]] for r in subset}
  group=next(iter(expected.values()))
  dest=next(g for g in expected.values() if g!=group)
  server.change_group(cur,"rename",group,"Temporary rename")
  server.change_group(cur,"merge","Temporary rename",dest)
  after=list(s.assignments(cur,rows))
  assert sum(r[-1]==dest for r in after)==sum(g in (group,dest) for g in expected.values())
  server.change_group(cur,"delete",dest,"")
  after=list(s.assignments(cur,rows))
  assert not any(r[-1] in (group,dest) for r in after)
  assert sum(r[5] for r in after)==total
  print('PASS. Temporary tables rolled back on exit.')
if __name__=='__main__':check()
