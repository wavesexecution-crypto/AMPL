const signedAccount=document.currentScript.dataset.user
async function dashboardPost(url,data){
 const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json','X-Account':signedAccount},body:JSON.stringify(data)})
 if(r.status===401){location.replace('/login');throw Error('Session expired')}
 if(r.status===403){location.reload();throw Error('Access denied')}
 return r
}
function watchRequests(bar,access){
 const demo=signedAccount==='pilot-admin'
 const panel=document.createElement('section')
 panel.style.cssText='position:relative;z-index:1;margin:12px 2%;background:white;border:1px solid #bddfd9;border-radius:12px;padding:16px 20px;color:#104641;font-size:14px;box-shadow:0 5px 18px #0047400a'
 panel.hidden=true
 panel.setAttribute('aria-live','polite')
 bar.after(panel)
 let busy=false,last=''
 async function refresh(action={}){
  if(busy)return
  busy=true
  try{
   const result=demo?{employees:action.id?[]:[['sample','Sample employee','employee@example.com',0]]}:await (await dashboardPost('/api/employees',action)).json()
   if(result.error){panel.querySelector('[role=alert]').textContent=result.error;return}
   const pending=result.employees.filter(row=>!row[3])
   const key=JSON.stringify(pending)
   if(!action.id && last===key)return
   last=key
   access.textContent=demo?'Preview request':'Employee access'+(pending.length?' ('+pending.length+')':'')
   panel.hidden=!pending.length&&!action.id
   panel.replaceChildren()
   const heading=document.createElement('strong')
   heading.textContent=(demo?'Demo · ':'')+(pending.length?'Employee access requests ('+pending.length+')':action.action==='approve'?'Request approved':'Request declined')
   panel.append(heading)
   if(!pending.length&&action.id){
    if(demo)heading.textContent+=' · No access changed'
    const close=document.createElement('button')
    close.className='btn';close.textContent='Dismiss';close.style.marginLeft='16px'
    close.onclick=()=>panel.hidden=true
    panel.append(close)
   }
   for(const [id,name,email] of pending){
    const row=document.createElement('div')
    row.style.cssText='display:flex;align-items:center;flex-wrap:wrap;gap:10px;margin-top:12px'
    const person=document.createElement('div')
    person.style.cssText='flex:1 1 220px;overflow-wrap:anywhere'
    person.textContent=name
    const address=document.createElement('div')
    address.style.cssText='font-size:13px;color:#526b6a;margin-top:4px'
    address.textContent=email
    person.append(address);row.append(person)
    for(const decision of ['Approve','Decline']){
     const button=document.createElement('button')
     button.className=decision==='Approve'?'btn primary':'btn'
     button.textContent=decision
     button.onclick=()=>refresh({id,action:decision.toLowerCase()})
     row.append(button)
    }
    panel.append(row)
   }
   const error=document.createElement('div')
   error.setAttribute('role','alert')
   panel.append(error)
  }catch{last='';panel.hidden=false;panel.textContent='Could not check access requests. Retrying shortly.'}
  finally{busy=false}
 }
 if(demo){
  access.textContent='Preview request'
  access.onclick=()=>{last='';refresh()}
 }else{
  access.onclick=()=>employeeAccess(refresh)
  setInterval(()=>{if(!document.hidden)refresh()},10000)
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh()})
  refresh()
 }
}
async function employeeAccess(refresh){
 const dialog=document.createElement('dialog')
 dialog.style.cssText='border:1px solid #cde6e3;border-radius:16px;padding:24px;width:min(480px,95vw);color:#103d3b'
 dialog.innerHTML='<h3>Employee access</h3><p>Approve up to two verified employees.</p><section></section><p role="alert"></p><button class="btn">Close</button>'
 dialog.querySelector('button').onclick=()=>dialog.close()
 dialog.onclose=()=>{dialog.remove();refresh()}
 document.body.append(dialog)
 dialog.showModal()
 async function load(data={}){
  const section=dialog.querySelector('section'),note=dialog.querySelector('[role=alert]')
  note.textContent=''
  try{
   const r=await (await dashboardPost('/api/employees',data)).json()
   if(r.error){note.textContent=r.error;return}
   section.textContent=r.employees.length?'':'No employee requests yet.'
   for(const [id,name,email,approved] of r.employees){
    const row=document.createElement('div')
    row.style.cssText='padding:16px 0;border-top:1px solid #d6e8e5;overflow-wrap:anywhere'
    row.textContent=name+' · '+(approved?'Approved':'Pending')
    const line=document.createElement('p')
    line.textContent=email;row.append(line)
    for(const action of approved?['remove']:['approve','decline']){
     const btn=document.createElement('button')
     btn.className=action==='approve'?'btn primary':'btn'
     btn.textContent=action==='approve'?'Approve':approved?'Revoke access':'Decline'
     btn.onclick=()=>{if(confirm(btn.textContent+' for '+email+'?'))load({id,action})}
     row.append(btn)
    }
    section.append(row)
   }
  }catch{note.textContent='Could not update access.'}
 }
 await load()
}
document.addEventListener('DOMContentLoaded',()=>{
 const bar=document.createElement('div')
 bar.style.cssText='position:relative;z-index:1;display:flex;align-items:center;justify-content:flex-end;flex-wrap:wrap;gap:10px;padding:10px 2% 0;font-size:13px;color:#145954;overflow-wrap:anywhere'
 bar.innerHTML='<span></span><button class="btn" type="button">Sign out</button>'
 document.querySelector('.topbar').after(bar)
 const exit=bar.querySelector('button')
 exit.onclick=async()=>{
  try{
   const r=await dashboardPost('/api/logout',{})
   if(r.ok){sessionStorage.clear();localStorage.setItem('ampl-logout',Date.now());location.replace('/login')}
  }catch{exit.textContent='Retry sign out'}
 }
 if(['admin','pilot-admin'].includes(signedAccount)){
  const access=document.createElement('button')
  access.className='btn';access.textContent='Employee access'
  bar.insertBefore(access,exit);watchRequests(bar,access)
 }
 async function check(){
  try{
   const r=await fetch('/api/session')
   if(r.status===401)return location.replace('/login')
   const session=await r.json()
   if(session.name!==signedAccount)return location.reload()
   if(signedAccount!=='admin')bar.querySelector('span').textContent=session.label
  }catch{}
 }
 addEventListener('pageshow',check)
 addEventListener('storage',e=>{if(e.key==='ampl-logout')check()})
 document.addEventListener('visibilitychange',()=>{if(!document.hidden)check()})
 setInterval(check,30000)
 check()
})

let lastReported=0
function reportBrowserError(){
 if(Date.now()-lastReported<60000)return
 lastReported=Date.now()
 dashboardPost('/api/client-error',{area:location.hash==='#documents'?'documents':'tasks'}).catch(()=>{})
}
window.addEventListener('error',reportBrowserError)
window.addEventListener('unhandledrejection',reportBrowserError)
