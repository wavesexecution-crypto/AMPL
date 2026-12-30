import app,tempfile,base64,re,json,webbrowser
from pathlib import Path
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as tmp:
    app.folder=Path(tmp)
    app.init()
    c=app.app.test_client()
    with c.session_transaction() as s:s['user']='Aisha'
    pages=[]
    for i in range(10):
        doc=BeautifulSoup(c.get(f'/?skeleton=1&k={i}').data.decode(),'html.parser')
        doc.select_one('.mode a').decompose()
        for node in doc.select('main form,main>p'):node.decompose()
        for a in doc.select('main a'):
            a['href']='#'+re.search(r'k=(\d+)',a['href'])[1]
        pages.append(doc.main.decode_contents())
doc.main.clear()
doc.select_one('header form').replace_with('Offline preview')
doc.select_one('.mast-report').decompose()
doc.select_one('.mast-logo')['href']='#0'
for i,a in enumerate(doc.select('nav a')):a['href']='#'+str(i)
for el in doc.select('script,link'):el.decompose()
doc.title.string='AMPL Accounts'
css=''
for path in map(Path,['static/assets/vendor/inter.css','static/css/benpos.css','static/app.css']):
    def embed(m):
        name=m[1].strip('"\'')
        if name.startswith('data:'):return m[0]
        file=path.parent/name
        if not file.is_file():return 'none'
        mime='font/ttf' if file.suffix=='.ttf' else 'image/webp'
        return 'url(data:'+mime+';base64,'+base64.b64encode(file.read_bytes()).decode()+')'
    css+=re.sub(r'url\(([^)]+)\)',embed,re.sub('@import[^;]+;','',path.read_text('utf8')))
script='const screens='+json.dumps(pages)+""";
function render(){
 const i=Number(location.hash.slice(1))||0;
 document.querySelector('main').innerHTML=screens[i]||screens[0];
 document.querySelectorAll('nav a').forEach((a,j)=>{a.classList.toggle('active',i===j);a.setAttribute('aria-current',i===j?'page':'false')});
 scrollTo(0,0)
}
onhashchange=render;render();
"""
out=Path('Accounts.html').resolve()
out.write_text(str(doc).replace('</body>','<script>'+script+'</script><script>'+Path('static/glyph-topbar.js').read_text('utf8')+'</script></body>').replace('</title>','</title><style>'+css+'</style>'),'utf8')
with sync_playwright() as p:
    b=p.chromium.launch(channel='chrome')
    page=b.new_page(offline=True)
    page.goto(out.as_uri())
    for i,title in enumerate(app.modules):
        page.locator('nav a').nth(i).click(timeout=3500)
        p.expect if False else None
        page.wait_for_function('t=>document.querySelector("h1")?.textContent===t',arg=title,timeout=3000)
    print('10 offline screens verified',flush=True)
    b.close()
print(webbrowser.open(out.as_uri()))
