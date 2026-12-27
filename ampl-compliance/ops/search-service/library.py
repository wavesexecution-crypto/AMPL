"""Live window into one confirmed OneDrive folder. Nothing from the files is stored on this PC."""
from graph_client import BASE, DRIVE, SECRET, Busy, Gone, Problem, graph
from urllib.parse import quote,unquote,urlsplit
from concurrent.futures import ThreadPoolExecutor
import json, re, time
HOST='amplcapital-my.sharepoint.com'
CONFIG=SECRET.with_name('confirmed-folder.json')
PAGE=25
recent={}
TYPES={'PDF':['pdf'],'Word':['docx','doc'],'Excel':['xlsx','xlsm','xls'],'PowerPoint':['pptx','ppt']}
def item_url(id):
    if not re.fullmatch('[A-Za-z0-9_-]+',id):raise Problem('Invalid item.')
    return BASE+'/items/'+id
def folder(path):
    parts=path.strip('/').split('/')
    if any(p in ('','.','..') for p in parts):raise Problem('Enter a folder path inside the drive.')
    row=graph(BASE+'/root:/'+quote('/'.join(parts),safe='/'))
    if ('folder' not in row or row.get('remoteItem') or row['parentReference']['driveId']!=DRIVE or
        row['name'].casefold()!=parts[-1].casefold() or urlsplit(row['webUrl']).hostname!=HOST):
        raise Problem('The selected location could not be verified.')
    return row
def scope():
    if not CONFIG.exists():raise Problem('Confirm the Compliance folder using Connect.cmd.')
    saved=CONFIG.read_text()
    if recent.get('saved')==saved and recent['until']>time.time():return recent['root']
    cfg=json.loads(saved)
    root=folder(cfg['path'])
    if root['id']!=cfg['id'] or root['webUrl']!=cfg['url']:raise Problem('Folder changed. Confirm it again.')
    recent.update(saved=saved,root=root,until=time.time()+60)
    return root
def listed(f,root):
    # Office files report a viewer link instead of their folder path, so only direct links can be prefix-checked.
    link=f.get('webUrl','')
    url=urlsplit(link)
    viewer=url.scheme=='https' and url.hostname==HOST and '/_layouts/15/' in url.path
    return (f.get('parentReference',{}).get('driveId')==DRIVE and 'remoteItem' not in f and 'deleted' not in f and
            (viewer or link.startswith(root['webUrl'].rstrip('/')+'/')))
def allowed(f,root):
    if not listed(f,root):return False
    parent=f['parentReference']
    if parent.get('id')==root['id']:return True
    above=root.get('parentReference',{}).get('path')
    if not above or not parent.get('path'):return False
    base=unquote(above).rstrip('/')+'/'+root['name']
    path=unquote(parent['path'])
    return not {'.','..'}.intersection(path.split('/')) and (path+'/').startswith(base+'/')
def next_page(link,base):
    # Keep only Microsoft's cursor and reuse our own folder address.
    path,_,cursor=link.partition('?')
    path=re.sub(r"\('([^']*)'\)",r'/\1',unquote(path).partition('/search(')[0])
    if path!=base.partition('/search(')[0] or not cursor:raise Problem('Unrecognized results page.')
    return base+'?'+cursor
def verified(root,id):
    f=graph(item_url(id))
    if not allowed(f,root) or 'file' not in f or f.get('id')!=id:raise Gone('This file is no longer in the selected folder.')
    return f
def place(f,root):
    path=unquote(f['parentReference'].get('path',''))
    top=unquote(root['parentReference']['path']).rstrip('/')+'/'
    return path[len(top):] if path.startswith(top) else root['name']
def hits(root,query):
    base=item_url(root['id'])+"/search(q='"+quote(query.replace("'","''"),safe='')+"')"
    url=base+'?$top=100'
    while url:
        try:batch=graph(url)
        except (Busy,Gone):raise
        except Problem as exc:
            raise Problem('The folder is connected, but Microsoft did not allow live search. It needs the Files.Read permission from IT, then SignIn.cmd.') from exc
        yield batch['value']
        link=batch.get('@odata.nextLink')
        url=next_page(link,base) if link else None
def search(root,data):
    query=data['query'].strip()[:240]
    if not query:raise Problem('Enter a keyword.')
    kinds=TYPES.get(data.get('kind'))
    start=max(0,int(data.get('page',0)))
    def check(f):
        if 'folder' in f or (kinds and f['name'].rsplit('.',1)[-1].lower() not in kinds):return None
        if f.get('parentReference',{}).get('path'):return f if 'file' in f and allowed(f,root) else None
        try:return verified(root,f['id'])
        except Gone:return None
    found=[]
    with ThreadPoolExecutor(4) as pool:
        for batch in hits(root,query):
            found+=[f for f in pool.map(check,batch) if f]
            if len(found)>start+PAGE:break
    files=[dict(id=f['id'],name=f['name'],path=place(f,root)) for f in found[start:start+PAGE]]
    return dict(files=files,more=len(found)>start+PAGE)
def status(root):
    next(hits(root,'a'))
    return dict(message='Shared Compliance library connected')
