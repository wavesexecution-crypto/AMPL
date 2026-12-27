"""Only the host operator connects the shared library. Never send Graph URLs to clients."""
import requests
from urllib.parse import urlsplit
import graph_client as client
import library as lib
from graph_client import Problem

LIMIT=64*1024*1024
OFFICE={'doc','docx','xls','xlsx','xlsm','ppt','pptx','rtf','odt','ods','odp'}
TYPES={'pdf':'application/pdf','png':'image/png','jpg':'image/jpeg','jpeg':'image/jpeg','txt':'text/plain'}

def root():
    if not client.settings.get('refresh'):
        raise Problem('Shared library setup pending. Contact the dashboard operator.')
    return lib.scope()

def content(url):
    headers={'Authorization':'Bearer '+client.token()}
    for _ in range(4):
        with requests.get(url,headers=headers,stream=True,timeout=(8,45),allow_redirects=False) as response:
            if response.status_code in (301,302,303,307,308):
                url=response.headers.get('Location','')
                parsed=urlsplit(url)
                host=parsed.hostname or ''
                if (parsed.scheme!='https' or parsed.port not in (443,None) or parsed.username is not None
                    or not (host in (lib.HOST,'southindia1-mediap.svc.ms') or host.endswith(('.files.1drv.com','.sharepointonline.com','.officeapps.live.com','.onedrive.com')))):
                    raise Problem('Unrecognised file delivery location.')
                headers={}
                continue
            if response.status_code!=200:
                raise Problem('File unavailable.')
            if int(response.headers.get('Content-Length',0))>LIMIT:raise Problem('Size limit reached.')
            body=bytearray()
            for chunk in response.iter_content(65536):
                if len(body)+len(chunk)>LIMIT:raise Problem('Size limit reached.')
                body.extend(chunk)
            return bytes(body)
    raise Problem('Too many redirects.')

def original(item):
    file=lib.verified(root(),item)
    url=file['webUrl']
    parsed=urlsplit(url)
    if parsed.scheme!='https' or parsed.netloc.lower()!=lib.HOST or chr(92) in url:
        raise Problem('Invalid OneDrive location.')
    return url

def preview(item):
    folder=root()
    file=lib.verified(folder,item)
    ext=file['name'].rsplit('.',1)[-1].lower()
    convert=ext in OFFICE
    mime='application/pdf' if convert else TYPES.get(ext)
    if not mime:raise Problem('Unsupported format.')
    data=content(lib.item_url(item)+'/content'+('?format=pdf' if convert else ''))
    if not data or (mime=='application/pdf' and not data.startswith(b'%PDF-')):
        raise Problem('Invalid preview.')
    current=lib.verified(folder,item)
    if current.get('eTag')!=file.get('eTag'):raise Problem('File changed during preview.')
    return data,mime

def api(path,data):
    folder=root()
    if path=='/status':return lib.status(folder)
    if path=='/search':return lib.search(folder,data)
    raise Problem('Invalid request.')
if __name__=='__main__':raise SystemExit('Use Dashboard.cmd for authenticated access.')
