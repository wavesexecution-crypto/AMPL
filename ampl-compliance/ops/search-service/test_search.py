import library as lib
import graph_client as client
import json,os,requests,tempfile,threading,time,urllib.request,urllib.error
from urllib.parse import parse_qs,urlsplit
from pathlib import Path
from unittest.mock import patch
HOST='https://amplcapital-my.sharepoint.com'
TOP='/drives/'+lib.DRIVE+'/root:'
ROOT=dict(id='ROOT',name='Compliance data',webUrl=HOST+'/Old/Compliance%20data',folder={},parentReference=dict(id='TOP',driveId=lib.DRIVE,path=TOP+'/Old'))
INSIDE=TOP+'/Old/Compliance%20data'
def office(id='A',name='Meeting.docx',path=INSIDE+'/Board%20papers'):
    return dict(id=id,name=name,webUrl=HOST+'/personal/x/_layouts/15/Doc.aspx?file='+name,parentReference=dict(id='SUB',driveId=lib.DRIVE,path=path),file={})
def reply(status,body={},headers={}):
    r=requests.Response();r.status_code=status;r.headers.update(headers);r._content=json.dumps(body).encode()
    return r
def serve(answer):
    asked=[]
    def request(method,url,**k):
        asked.append(method+' '+url)
        return answer(url)
    return asked,patch.object(client,'token',lambda:'t'),patch.object(client.web,'request',request)
def refused(call):
    try:call()
    except lib.Problem as exc:return str(exc)
    raise AssertionError('should have been refused')

def test_only_files_inside_the_folder_are_allowed():
    assert lib.allowed(office(),ROOT)
    for path in (TOP+'/Old/Compliance%20data%20of%20CGFL',TOP+'/Old',TOP,None):
        assert not lib.allowed(office(path=path),ROOT),path
    assert not lib.allowed(dict(office(),webUrl='https://example.com/_layouts/15/Doc.aspx?file=x'),ROOT)
    assert not lib.allowed(dict(office(),remoteItem={}),ROOT)
    other=office();other['parentReference']['driveId']='other'
    assert not lib.allowed(other,ROOT)

def test_search_asks_microsoft_live_and_drops_outside_files():
    hits=[office(),office('B',path=TOP+'/Desktop'),dict(id='D',name='Folder',folder={},webUrl=ROOT['webUrl']+'/Folder',parentReference=dict(id='ROOT',driveId=lib.DRIVE,path=INSIDE))]
    asked,a,b=serve(lambda url:reply(200,{'value':hits}))
    with a,b:out=lib.search(ROOT,{'query':"director's report"})
    assert out=={'files':[dict(id='A',name='Meeting.docx',path='Compliance data/Board papers')],'more':False},out
    assert len(asked)==1 and asked[0].startswith('GET '+lib.BASE+"/items/ROOT/search(q='director%27%27s%20report')"),asked

def test_hits_without_a_path_are_looked_up_before_showing():
    bare=[dict(office(i),parentReference=dict(id='SUB',driveId=lib.DRIVE)) for i in 'ABC']
    def answer(url):
        if '/search(' in url:return reply(200,{'value':bare})
        if url.endswith('/A'):return reply(200,office())
        if url.endswith('/B'):return reply(200,office('B',path=TOP+'/Desktop'))
        return reply(404)
    _,a,b=serve(answer)
    with a,b:assert [f['id'] for f in lib.search(ROOT,{'query':'x'})['files']]==['A']

def test_file_type_filter_and_show_more():
    hits=[office('W%d'%n,'%d.docx'%n) for n in range(30)]+[office('P','p.pdf')]
    base=lib.BASE.replace('!','%21')+"/items/ROOT/search(q='x')"
    def answer(url):return reply(200,{'value':hits[20:]} if 'skiptoken' in url else {'value':hits[:20],'@odata.nextLink':base+'?$skiptoken=1'})
    asked,a,b=serve(answer)
    with a,b:
        first=lib.search(ROOT,{'query':'x','kind':'Word','page':0});second=lib.search(ROOT,{'query':'x','kind':'Word','page':25})
        assert [f['id'] for f in first['files']+second['files']]==['W%d'%n for n in range(30)] and first['more'] and not second['more']
        assert [f['id'] for f in lib.search(ROOT,{'query':'x','kind':'PDF'})['files']]==['P']
    assert all(u.startswith('GET '+lib.BASE+'/items/ROOT/search(') for u in asked)

def test_other_next_page_addresses_are_refused():
    _,a,b=serve(lambda url:reply(200,{'value':[],'@odata.nextLink':'https://example.com/x?$skiptoken=1'}))
    with a,b:refused(lambda:lib.search(ROOT,{'query':'x'}))

def test_missing_search_permission_is_explained():
    for status in (403,500):
        _,a,b=serve(lambda url:reply(status))
        with a,b:assert 'permission' in refused(lambda:lib.search(ROOT,{'query':'x'}))

def test_preview_only_inside_the_folder():
    import server
    path=[INSIDE]
    asked,a,b=serve(lambda url:reply(200,office(path=path[0])))
    with a,b,patch.object(server,'root',lambda:ROOT),patch.object(server,'content',return_value=b'%PDF-test') as read:
        assert server.preview('A')==(b'%PDF-test','application/pdf')
        read.assert_called_once_with(lib.BASE+'/items/A/content?format=pdf')
        path[0]=TOP+'/Desktop'
        refused(lambda:server.preview('A'));refused(lambda:server.preview('../root'))
        assert read.call_count==1

def test_shared_connection_required():
    import server
    with tempfile.TemporaryDirectory() as folder,profile(folder),patch.object(lib,'scope') as scope:
        refused(lambda:server.api('/search',{'query':'board'}))
        scope.assert_not_called()

def test_redirect_never_forwards_graph_token():
    import server
    from unittest.mock import MagicMock
    redirect=MagicMock(status_code=302,headers={'Location':HOST+'/file'})
    final=MagicMock(status_code=200,headers={})
    final.iter_content.return_value=[b'%PDF-test']
    with patch.object(client,'token',return_value='sample'),patch.object(server.requests,'get') as get:
        get.return_value.__enter__.side_effect=[redirect,final,redirect]
        assert server.content(lib.BASE+'/items/A/content')==b'%PDF-test'
        assert get.call_args_list[1].kwargs['headers']=={}
        redirect.headers['Location']='https://example.org/file'
        refused(lambda:server.content(lib.BASE+'/items/A/content'))
        assert get.call_count==3

def test_nothing_is_written_to_disk():
    with tempfile.TemporaryDirectory() as folder,patch.object(lib,'SECRET',Path(folder)/'s'):
        _,a,b=serve(lambda url:reply(200,{'value':[office()]}))
        with a,b:lib.search(ROOT,{'query':'x'})
        assert os.listdir(folder)==[]
    assert not hasattr(lib,'database') and not hasattr(lib,'download')

def profile(folder):
    folder=Path(folder)
    return patch.multiple(client,SECRET=folder/'graph.dpapi',USER=folder/'signin.dpapi',cache={})

def test_saved_sign_in_is_used_renewed_and_encrypted():
    sent=[]
    def post(url,data,**k):
        sent.append(data)
        return reply(200,dict(access_token='user%d'%len(sent),refresh_token='next%d'%len(sent),expires_in=3600))
    with tempfile.TemporaryDirectory() as folder,profile(folder),patch.object(client.requests,'post',post):
        client.save(client.SECRET,'app-secret');client.save(client.USER,'first')
        assert b'first' not in client.USER.read_bytes()
        assert client.token()=='user1' and client.token()=='user1'
        assert sent[0]['grant_type']=='refresh_token' and sent[0]['refresh_token']=='first' and 'client_secret' not in sent[0]
        assert client.load(client.USER)=='next1'
        client.cache['until']=0
        assert client.token()=='user2' and sent[1]['refresh_token']=='next1'

def test_new_sign_in_replaces_app_token_without_restart():
    def post(url,data,**k):return reply(200,dict(access_token=data['grant_type'],refresh_token='r',expires_in=3600))
    with tempfile.TemporaryDirectory() as folder,profile(folder),patch.object(client.requests,'post',post):
        client.save(client.SECRET,'app-secret');assert client.token()=='client_credentials'
        client.save(client.USER,'first');assert client.token()=='refresh_token'

def test_expired_sign_in_says_what_to_do():
    with tempfile.TemporaryDirectory() as folder,profile(folder),patch.object(client.requests,'post',lambda *a,**k:reply(400,{'error':'invalid_grant'})):
        client.save(client.USER,'old')
        assert 'SignIn.cmd' in refused(client.token)

def sign_in(drive,change=lambda q:q):
    import signin
    seen={}
    def browser(url):
        q={k:v[0] for k,v in parse_qs(urlsplit(url).query).items()};seen.update(q)
        back=change(dict(code='CODE',state=q['state']))
        def visit():
            try:urllib.request.urlopen(q['redirect_uri'].replace('localhost','127.0.0.1')+'/?'+'&'.join(k+'='+v for k,v in back.items()),timeout=5).read()
            except urllib.error.HTTPError:pass
        threading.Thread(target=visit).start()
        return True
    def post(url,data,**k):
        seen['exchange']=data
        return reply(200,dict(access_token='a',refresh_token='REFRESH',expires_in=3600))
    with patch.object(signin.webbrowser,'open',browser),patch.object(client.requests,'post',post),patch.object(client.requests,'get',lambda *a,**k:reply(200,{'id':drive})):
        try:signin.sign_in(wait=5)
        finally:seen['saved']=client.USER.exists() and client.load(client.USER)
    return seen

def test_sign_in_saves_only_the_compliance_account():
    with tempfile.TemporaryDirectory() as folder,profile(folder):
        seen=sign_in(client.DRIVE)
        assert seen['saved']=='REFRESH' and seen['code_challenge_method']=='S256' and seen['exchange']['code_verifier']
        assert 'Files.Read' in seen['scope'] and 'All' not in seen['scope'] and 'Write' not in seen['scope']
    with tempfile.TemporaryDirectory() as folder,profile(folder):
        assert 'compliance@' in refused(lambda:sign_in('someone-elses-drive')) and not client.USER.exists()

def test_sign_in_rejects_a_forged_reply():
    with tempfile.TemporaryDirectory() as folder,profile(folder):
        refused(lambda:sign_in(client.DRIVE,lambda q:dict(q,state='wrong')));assert not client.USER.exists()

def test_folder_check_is_reused_briefly_for_speed():
    with tempfile.TemporaryDirectory() as folder,profile(folder),patch.object(lib,'CONFIG',Path(folder)/'c.json'),patch.object(lib,'recent',{}):
        client.save(client.USER,'x')
        lib.CONFIG.write_text(json.dumps(dict(path='Old/Compliance data',id='ROOT',url=ROOT['webUrl'])))
        asked,a,b=serve(lambda url:reply(200,ROOT))
        with a,b:
            assert lib.scope()==ROOT and lib.scope()==ROOT and len(asked)==1
            lib.recent['until']=0;lib.scope();assert len(asked)==2

if __name__=='__main__':
    failed=0
    for name,fn in list(globals().items()):
        if name.startswith('test') and callable(fn):
            try:fn()
            except Exception as exc:failed+=1;print('FAIL',name,type(exc).__name__,exc)
            else:print('ok  ',name)
    print('Offline tests '+('FAILED' if failed else 'passed'))
    raise SystemExit(bool(failed))

def test_open_original():
    import server
    with patch.object(server,'root',lambda:ROOT),patch.object(lib,'graph') as get:
        get.return_value=office()
        assert server.original('A')==office()['webUrl']
        get.return_value=office(path=TOP+'/Desktop')
        refused(lambda:server.original('A'))
        get.return_value=dict(office(),webUrl='https://example.org/other')
        refused(lambda:server.original('A'))
