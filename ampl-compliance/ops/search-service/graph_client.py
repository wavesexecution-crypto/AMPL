from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote,urlsplit
import os,time,json,re,threading,requests,win32crypt
ROOT=Path(__file__).resolve().parent.parent/'public'
TENANT=os.getenv('AMPL_TENANT','')
CLIENT=os.getenv('AMPL_CLIENT','')
DRIVE=os.getenv('AMPL_DRIVE','')
BASE='https://graph.microsoft.com/v1.0/drives/'+DRIVE
SECRET=Path(os.environ['LOCALAPPDATA'])/'AMPLCompliance'/'graph.dpapi'
USER=SECRET.with_name('signin.dpapi')
LOGIN='https://login.microsoftonline.com/'+TENANT+'/oauth2/v2.0'
USER_SCOPE='offline_access https://graph.microsoft.com/Files.Read'
web=requests.Session() # keeps the connection open so searches start faster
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
def save(path,value):
 path.parent.mkdir(exist_ok=True)
 path.write_bytes(win32crypt.CryptProtectData(value.encode(),'AMPL Graph',None,None,None,0))
def load(path):return win32crypt.CryptUnprotectData(path.read_bytes(),None,None,None,0)[1].decode()
def token():
 with lock:
  given=os.getenv('AMPL_GRAPH_CLIENT_SECRET')
  user=USER.exists()
  source=USER.stat().st_mtime_ns if user else 'app'
  if cache.get('until',0)>time.time() and cache.get('source')==source:return cache['token']
  if user:data=dict(client_id=CLIENT,grant_type='refresh_token',refresh_token=load(USER),scope=USER_SCOPE)
  else:
   secret=given or (load(SECRET) if SECRET.exists() else None)
   if not secret:raise Problem('Microsoft sign-in required. Run SignIn.cmd on this PC.')
   data=dict(client_id=CLIENT,client_secret=secret,grant_type='client_credentials',scope='https://graph.microsoft.com/.default')
  r=requests.post(LOGIN+'/token',data=data,timeout=15,allow_redirects=False)
  if r.status_code!=200:
   if user and r.status_code==400:raise Problem('The Microsoft sign-in has expired. Run SignIn.cmd on this PC.')
   raise Problem('Microsoft sign-in failed. Check the app credential and tenant with IT.')
  data=r.json()
  if user and data.get('refresh_token'):
   save(USER,data['refresh_token'])
   source=USER.stat().st_mtime_ns
  cache.update(token=data['access_token'],until=time.time()+int(data['expires_in'])-120,source=source)
  return cache['token']
def graph(path,post=False):
 if not path.startswith(BASE+'/'):raise Problem('Unexpected drive link.')
 r=web.request('POST' if post else 'GET',path,headers={'Authorization':'Bearer '+token()},json={} if post else None,timeout=25,allow_redirects=False)
 if r.status_code==403:raise Problem('Microsoft denied access. Verify the site-specific Read assignment with IT.')
 if r.status_code in BUSY:raise Busy(r)
 if r.status_code==404:raise Gone('Microsoft could not find this item. Check the folder path or refresh after sync.')
 if r.status_code!=200:raise Problem('Microsoft Graph returned HTTP '+str(r.status_code)+'. Check the drive and app permissions.')
 return r.json()
