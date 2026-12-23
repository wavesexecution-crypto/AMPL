import zipfile,io,openpyxl,sqlite3,re,datetime,hashlib,json
from pathlib import Path
source=(Path(__file__).resolve().parents[1] / 'OneDrive_1_12-23-2026 (1).zip')
target=(Path(__file__).resolve().parents[1] / 'output/2026-bo-staging.sqlite3')
target.parent.mkdir(exist_ok=True)
db=sqlite3.connect(target)
db.executescript("""create table if not exists reports(date text primary key,filename text,sha256 text,records integer,total integer);
create table if not exists holdings(date text,row_num integer,pan text,name text,shares integer,source text,dp text,folio text,primary key(date,row_num));""")
issues=[]; done=0
with zipfile.ZipFile(source) as z:
 for package in z.namelist():
  if not package.lower().endswith('.zip'):continue
  with zipfile.ZipFile(io.BytesIO(z.read(package))) as n:
   files=[x for x in n.namelist() if 'bolistreport-' in x.lower() and x.lower().endswith('.xlsx')]
   if len(files)!=1:issues.append([package,'BO count']);continue
   fname=files[0];m=re.search(r'(2026-\d\d-\d\d)',fname)
   if not m:issues.append([package,'missing date']);continue
   date=m.group();raw=n.read(fname);digest=hashlib.sha256(raw).hexdigest()
   old=db.execute('select sha256 from reports where date=?',(date,)).fetchone()
   if old:
    if old[0]!=digest:issues.append([package,'conflicting duplicate '+date])
    continue
   w=openpyxl.load_workbook(io.BytesIO(raw),read_only=True,data_only=True)
   rows=w.worksheets[0].values
   company=str(next(rows)[0]); title=str(next(rows)[0]); header=[str(x or '').strip().upper() for x in next(rows)]
   match=re.search(r'AS ON\s+(\d{1,2}-[A-Za-z]+-\d{4})',title,re.I)
   if not match or datetime.datetime.strptime(match[1],'%d-%B-%Y').date().isoformat()!=date or company.upper() not in ('AMPL CAPITAL LIMITED','CREDENT GLOBAL FINANCE LIMITED'):
    issues.append([package,'company or date mismatch']);continue
   vals=[];declared=None
   for number,row in enumerate(rows,4):
    if not any(x is not None for x in row):continue
    r=dict(zip(header,row));shares=r.get('SHARES BALANCE')
    if str(r.get('PAN') or '').strip().upper()=='TOTAL':
     declared=int(shares);continue
    name=str(r.get('NAME') or '').strip()
    if not name or not isinstance(shares,(int,float)) or shares<0 or int(shares)!=shares:
     issues.append([package,'invalid row '+str(number)]); vals=[];break
    vals.append((date,number,str(r.get('PAN') or '').strip().upper(),name,int(shares),str(r.get('SOURCE') or '').strip().upper(),str(r.get('DP ID') or '').strip(),str(r.get('FOLIO NO') or '').strip()))
   w.close()
   if not vals or declared is None or sum(r[4] for r in vals)!=declared:
    issues.append([package,'total mismatch']);continue
   with db:
    db.execute('insert into reports values (?,?,?,?,?)',(date,fname,digest,len(vals),declared))
    db.executemany('insert into holdings values (?,?,?,?,?,?,?,?)',vals)
   done+=1
   print(date,len(vals),declared,flush=True)
print('LOADED',done,'ISSUES',json.dumps(issues),flush=True)
db.close()
