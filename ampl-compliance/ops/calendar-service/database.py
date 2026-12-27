import os,win32crypt,win32clipboard,psycopg
from pathlib import Path
from urllib.parse import urlsplit
dest=Path(os.environ['LOCALAPPDATA'])/'AMPLCompliance'/'calendar.dpapi'
def connect():
 return psycopg.connect(win32crypt.CryptUnprotectData(dest.read_bytes(),None,None,None,0)[1].decode(),connect_timeout=10)
