import unittest,tempfile,contextlib,io,threading
from datetime import date
import app as m
from werkzeug.serving import make_server
class Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
    cls.temp=tempfile.TemporaryDirectory()
    m.folder=m.Path(cls.temp.name)
    out=io.StringIO()
    with contextlib.redirect_stdout(out):m.init()
    cls.pw=dict(s.split() for s in (m.folder/'demo-login.txt').read_text().splitlines())
 def test_import(self):
    self.login('Mira')
    def preview():return self.post('/?k=1',action='Preview',columns='Ref,Title,Date,Category,Amount',source=(io.BytesIO((m.root/'demo.csv').read_bytes()),'demo.csv'))
    self.assertEqual(preview(),200)
    db=m.connect()
    key=db.execute('select key from staging').fetchone()[0]
    self.assertEqual(self.post('/?k=1',action='Import',batch=key),302)
    self.assertEqual(preview(),409)
    db.close()
    m.app.testing=True
 def login(self,u):
    self.c=m.app.test_client()
    self.c.get('/login')
    self.assertEqual(self.post('/login',user=u,password=self.pw[u]),302)
 def post(self,path,**kw):
    with self.c.session_transaction() as s:kw['token']=s['token']
    return self.c.post(path,data=kw).status_code
 def test_stale_login(self):
    self.c=m.app.test_client()
    data=dict(user='Aisha',password=self.pw['Aisha'],token='expired')
    response=self.c.post('/login',data=data,follow_redirects=True)
    self.assertEqual(response.history[0].status_code,303)
    self.assertIn(b'sign-in form expired',response.data)
    self.assertEqual(self.c.get('/api/session').status_code,401)
    self.assertEqual(self.post('/login',user='Aisha',password=self.pw['Aisha']),302)
    self.assertEqual(self.c.get('/api/session').json['user'],'Aisha')
    self.assertEqual(self.c.post('/',data={'token':'expired'}).status_code,403)
 def test_money(self):
    self.assertEqual(m.money(m.cents('1234567.09')),'12,34,567.09')
 def test_routes(self):
    self.login('Aisha')
    for k in range(10):self.assertEqual(self.c.get('/?k='+str(k)).status_code,200)
    for q in range(1,5):self.assertEqual(self.c.get('/?q='+str(q)).status_code,200)
 def test_isolation(self):
    self.login('Mira')
    for path in ['/?e=Birch+Demo','/?e=All','/?k=3&export=1']:self.assertEqual(self.c.get(path).status_code,403)
    self.assertEqual(self.c.post('/').status_code,403)
    self.login('Alex')
    self.assertEqual(self.c.get('/').status_code,403)
    self.login('Sam')
    self.assertEqual(self.c.get('/?e=All').status_code,200)
    self.assertEqual(self.c.get('/?k=3').status_code,403)
 def test_invoice(self):
    self.login('Aisha')
    url='/?k=3'
    d=str(date.today())
    fields=dict(action='Create',day=d,due=d,title='Test',ref='Test',Vendor='V',owner='Mira',Base='100',CGST='9',SGST='9',IGST='0',TDS='1',Adjustment='0')
    self.assertEqual(self.post(url,**fields,parent=99999),404)
    self.assertEqual(self.post(url,**fields),302)
    self.assertEqual(self.post(url,**fields),409)
    db=m.connect()
    i=db.execute("select id from item where ref='TEST'").fetchone()[0]
    def act(a,v,**kw):return self.post(url,action=a,id=i,version=v,**kw)
    self.assertEqual(act('Verified',1),302)
    self.assertEqual(act('Submitted',1),409)
    self.assertEqual(act('Submitted',2),302)
    self.assertEqual(act('Approved',3),403)
    self.login('Dev')
    self.assertEqual(act('Approved',3),302)
    self.assertEqual(act('Record',4,value='17.01',date=d,reference='P1'),302)
    self.assertEqual(act('Record',5,value='100',date=d,reference='P2'),400)
    self.assertIn(b'99.99',self.c.get(url).data)
    self.login('Aisha')
    self.assertEqual(self.post('/',action='Lock',month=d[:7]),302)
    self.assertEqual(act('Update',5),409)
    self.assertEqual(self.post('/',action='Reopen period',month=d[:7]),400)
    self.assertEqual(self.post('/',action='Reopen period',month=d[:7],reason='Correct synthetic invoice'),302)
    db.close()
 def test_browser(self):
    from playwright.sync_api import sync_playwright
    server=make_server('127.0.0.1',0,m.app)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as p:
            b=p.chromium.launch(channel='chrome')
            page=b.new_page()
            page.goto(f'http://127.0.0.1:{server.server_port}/login')
            page.fill('[name=password]',self.pw['Aisha'])
            page.click('button')
            page.wait_for_selector('strong',timeout=4000)
            for w in (1440,390):
                page.set_viewport_size(dict(width=w,height=920))
                page.screenshot(path=str(m.folder/f'preview-{w}.png'),full_page=True)
                self.assertTrue(page.evaluate('document.documentElement.scrollWidth<=innerWidth'))
            page.locator('#nav a').first.wait_for()
            page.get_by_role('link',name='Task bar',exact=True).click()
            page.locator('main>details summary').click()
            for x in ['ref','title','Priority']:page.fill(f'main>details [name={x}]','Browser check')
            page.on('dialog',lambda dialog:dialog.accept())
            page.click('button[value=Create]')
            page.wait_for_selector('td summary:text("Browser check")',timeout=4000)
            b.close()
    finally:server.shutdown()

