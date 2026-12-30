async function driveApi(action,data={}){
  const response=await dashboardPost('/api/'+action,data).catch(()=>{throw Error('Shared search service unavailable.')})
  const result=await response.json().catch(()=>({error:'Shared search service unavailable.'}))
  if(result.error||!response.ok) throw Error(result.error||'Shared search service unavailable.')
  return result
}
function showDocuments(){

  const root=document.createElement('section')
  root.id='library'
  el('#view').replaceChildren(root)
  root.innerHTML=`
    <header><h1>Compliance library</h1><button class="btn" id="connect"></button></header>
    <p id="source"></p>
    <form><input type="search" aria-label="Search documents" placeholder="Search file names and document text" maxlength="240">
    <div id="file-types" role="group" aria-label="File type">
      ${['All files','PDF','Word','Excel','PowerPoint'].map((name,i)=>`<button type="button" aria-pressed="${i===0}">${name}</button>`).join('')}
    </div>
    <button class="btn primary">Search</button></form>
    <div class="panes"><section class="card"><h3>Files</h3><p role="status"></p><div id="matches"></div><button class="btn" id="more" hidden>Show more</button></section>
    <section class="card" id="reader" aria-label="Document preview"></section></div>`
  const get=s=>root.querySelector(s)
  const login=get('#connect'), source=get('#source'), status=get('[role=status]'), list=get('#matches'), reader=get('#reader'), more=get('#more')
  let page=0, version=0, selection=0, query='',kind=''
  let objectUrl
  function release(){
    if(objectUrl) URL.revokeObjectURL(objectUrl)
    objectUrl=null
  }
  const observer=new MutationObserver(()=>{
    if(!root.isConnected || root.closest('[hidden]')){
      selection++;release()
      reader.innerHTML='<h3>Preview</h3><p>Select a file to open it here.</p>'
      if(!root.isConnected)observer.disconnect()
    }
  })
  observer.observe(root.parentElement,{childList:true,attributes:true,attributeFilter:['hidden']})
  function clear(){
    release()
    version++; selection++; page=0; list.replaceChildren(); more.hidden=true
    reader.innerHTML='<h3>Preview</h3><p>Select a file to open it here.</p>'
  }
  clear()
  login.textContent='Check connection'
  login.onclick=async()=>{
    login.disabled=true
    source.textContent='Checking shared library…'
    try {
      const info=await driveApi('status')
      source.textContent=info.message
    } catch(e){ source.textContent=e.message }
    finally {login.disabled=false}
  }
  login.click()
  async function open(file,button){
    const current=++selection
    list.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b===button)))
    reader.innerHTML='<h3></h3><div class="file-actions"><a class="original" target="_blank" rel="noopener noreferrer">Open this file in OneDrive ↗</a></div><p>Loading preview…</p>'
    reader.firstChild.textContent=file.name
    const actions=reader.querySelector('.file-actions')
    actions.firstChild.href='/api/onedrive/'+encodeURIComponent(file.id)
    const note=reader.querySelector('p')
    if(innerWidth<800) reader.scrollIntoView({block:'nearest'})
    release()
    try {
      const response=await dashboardPost('/api/preview',{id:file.id})
      if(!response.ok)throw Error()
      const blob=await response.blob()
      if(current!==selection)return
      if(blob.type.startsWith('text/plain')){
        const article=document.createElement('article')
        article.textContent=await blob.text()
        note.replaceWith(article)
        return
      }
      const pdf=blob.type==='application/pdf'
      if(!pdf && !['image/jpeg','image/png'].includes(blob.type))throw Error()
      objectUrl=URL.createObjectURL(blob)
      const frame=document.createElement(pdf?'iframe':'img')
      frame.title=file.name;frame.src=objectUrl
      frame.style.maxWidth='100%'
      const link=document.createElement('a')
      link.className='open-preview'
      link.title='Open preview in a new tab'
      link.innerHTML='Open preview <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 4h6v6m0-6L10 14M10 5H6a2 2 0 0 0-2 2v11a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-4"/></svg>'
      link.href=objectUrl;link.target='_blank';link.rel='noopener noreferrer'
      actions.append(link)
      note.replaceWith(frame)
    } catch {
      note.textContent='Preview unavailable. Supported previews include PDF, Office documents, JPG, PNG and plain text up to 64 MB.'
    }
  }
  async function search(){
    const id=++version
    more.hidden=true; status.textContent='Searching…'
    try {
      const {files,more:next}=await driveApi('search',{query,kind,page})
      if(id!==version) return
      for(const file of files){
        const button=document.createElement('button')
        button.innerHTML='<strong></strong><small></small>'
        button.firstChild.textContent=file.name
        button.lastChild.textContent=file.path
        button.onclick=()=>open(file,button)
        list.append(button)
      }
      page+=25; more.hidden=!next
      status.textContent=list.children.length ? list.children.length+' shown' : 'No matching files. Try another keyword.'
    } catch(e){if(id===version){status.textContent=e.message; more.hidden=!page}}
  }
  get('form').onsubmit=e=>{
    e.preventDefault()
    clear();query=get('input').value.trim();kind=get('#file-types [aria-pressed=true]').textContent
    if(query) search()
    else status.textContent='Enter a keyword.'
  }
  more.onclick=search
  get('#file-types').onclick=e=>{
    if(e.target.tagName!=='BUTTON') return
    get('#file-types [aria-pressed=true]').setAttribute('aria-pressed','false')
    e.target.setAttribute('aria-pressed','true')
    if(get('input').value.trim()) get('form').requestSubmit()
  }
  status.textContent='Enter a keyword to search the Compliance folder.'
}
