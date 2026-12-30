import json,os,requests,threading,time
from cryptography.fernet import Fernet
from database import connect
settings=json.loads(os.environ.get('AMPL_GRAPH','{}'))
DRIVE=settings.get('drive','')
BASE='https://graph.microsoft.com/v1.0/drives/'+DRIVE
web=requests.Session()
lock=threading.Lock()
cache={}
class Problem(Exception): pass
class Gone(Problem): pass
class Busy(Problem):
 def __init__(self,response):
  super().__init__('Microsoft is busy. Retry shortly.')
  value=response.headers.get('Retry-After','')
  self.wait=int(value) if value.isdigit() else None
BUSY=(429,503,504,509)

def token():
 with lock:
  if cache.get('until',0)>time.time():return cache['token']
  cipher=Fernet(settings['key'].encode())
  with connect() as c:
   c.execute("select pg_advisory_xact_lock(61418102)")
   row=c.execute("select value from ampl_compliance.hosted_keys where name='graph'").fetchone()
   refresh=cipher.decrypt(row[0].encode()).decode() if row else settings['refresh']
   r=requests.post('https://login.microsoftonline.com/'+settings['tenant']+'/oauth2/v2.0/token',
       data=dict(client_id=settings['client'],grant_type='refresh_token',refresh_token=refresh,
       scope='offline_access https://graph.microsoft.com/Files.Read'),timeout=15,allow_redirects=False)
   if r.status_code!=200:raise Problem('Shared sign-in needs renewal.')
   result=r.json()
   if result.get('refresh_token'):
    c.execute("insert into ampl_compliance.hosted_keys values('graph',%s) on conflict(name) do update set value=excluded.value",(cipher.encrypt(result['refresh_token'].encode()).decode(),))
  cache.update(token=result['access_token'],until=time.time()+result['expires_in']-180)
  return cache['token']
def graph(path,post=False):
 if not path.startswith(BASE+'/'):raise Problem('Unexpected drive link.')
 r=web.request('POST' if post else 'GET',path,headers={'Authorization':'Bearer '+token()},json={} if post else None,timeout=25,allow_redirects=False)
 if r.status_code==403:raise Problem('Microsoft denied access. Verify the site-specific Read assignment with IT.')
 if r.status_code in BUSY:raise Busy(r)
 if r.status_code==404:raise Gone('Microsoft could not find this item. Check the folder path or refresh after sync.')
 if r.status_code!=200:raise Problem('Microsoft Graph returned HTTP '+str(r.status_code)+'. Check the drive and app permissions.')
 return r.json()
