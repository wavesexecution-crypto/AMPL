function shiftDeadline(iso,years){
  if(!iso) return ''
  const [y,m,d]=iso.split('-').map(Number)
  const last=new Date(Date.UTC(y+years,m,0)).getUTCDate()
  return new Date(Date.UTC(y+years,m-1,Math.min(d,last))).toISOString().slice(0,10)
}
function fiscalLabel(year){
  return 'FY '+year+'–'+String(year+1).slice(-2)
}
function annualTasks(year){
  const offset=year-2026
  const shift=text=>text.replace(/20[0-9]{2}/g,value=>String(Number(value)+offset))
  return calendarEntries.map((t,i)=>({
    ...t,id:'ampl-fy'+String(year).slice(-2)+'-'+String(year+1).slice(-2)+'-'+(i+1),
    period:t.period.startsWith('FY ')?fiscalLabel(year):shift(t.period),
    trigger:shift(t.trigger),due:shiftDeadline(t.due,offset),taken:false,done:false
  }))
}
function indiaYear(){
  return Number(new Intl.DateTimeFormat('en-US',{year:'numeric',timeZone:'Asia/Kolkata'}).format(new Date()))
}
const initialYear=indiaYear()
const requested=Number(new URLSearchParams(location.search).get('cycle'))
const cycle=Number.isInteger(requested)&&requested>=2026&&requested<=initialYear?requested:initialYear
const calendarKey='ampl-compliance-'+signedAccount+'-tasks'+(cycle===2026?'':'-'+cycle)
const existingCalendar=sessionStorage.getItem(calendarKey)
if(existingCalendar && !sessionStorage.getItem(calendarKey+'-fresh') && !sessionStorage.getItem(calendarKey+'-revision')){
 sessionStorage.setItem(calendarKey+'-pending','1')
}
if(!existingCalendar)sessionStorage.setItem(calendarKey+'-fresh','1')
const calendarBar=document.createElement('div')
calendarBar.className='cycle-bar'
calendarBar.innerHTML='<label>Calendar year <select aria-label="Calendar year"></select></label><span role="status"></span>'
const yearMenu=calendarBar.querySelector('select')
for(let y=initialYear;y>=2026;y--)yearMenu.add(new Option(y,y,false,y===cycle))
if(cycle>2026){
 const previous=document.createElement('button')
 previous.className='btn'
 previous.textContent='Review '+(cycle-1)+' deadlines'
 previous.onclick=()=>switchYear(cycle-1)
 calendarBar.append(previous)
}
const message=calendarBar.querySelector('span')
function switchYear(y){
 const url=new URL(location.href)
 url.searchParams.set('cycle',y)
 location.assign(url)
}
yearMenu.onchange=()=>switchYear(yearMenu.value)
function mountCalendar(){
 const home=document.querySelector('#home-panel')||document.querySelector('#view')
 if(home && !home.querySelector("#library"))home.prepend(calendarBar)
}
let synchronising=false
async function calendarRequest(data){
 const response=await dashboardPost('/api/calendar',{year:cycle,...data})
 const result=await response.json()
 if(result.error||!response.ok)throw Error()
 return result
}
const calendarReadOnly=['admin','pilot-admin'].includes(signedAccount)
const pendingKey=calendarKey+'-pending',revisionKey=calendarKey+'-revision',baseKey=calendarKey+'-base',freshKey=calendarKey+'-fresh'
const readTasks=key=>JSON.parse(sessionStorage.getItem(key)||'[]')
const taskDialogOpen=()=>Boolean(document.querySelector('#task-dialog[open]'))
function redrawCalendar(){
 if(document.querySelector('#task-list'))showTasks()
 if(document.querySelector('#records'))refresh()
}
// Called by the task page. shown is the list as this page last drew it, tasks is that list with the new edit.
// Another tab or a sync may have moved the stored list on, so only this page's own change is applied to it.
function saveCalendarEdit(shown,tasks){
 const stored=readTasks(calendarKey)
 const result=calendarMerge.rebase(shown,tasks,stored)
 const pending=sessionStorage.getItem(pendingKey)
 let base=pending?sessionStorage.getItem(baseKey)&&readTasks(baseKey):stored
 if(base){
  for(const {key} of result.clashes)base=calendarMerge.replace(base,key,calendarMerge.get(shown,key))
  sessionStorage.setItem(baseKey,JSON.stringify(base))
 }
 sessionStorage.setItem(calendarKey,JSON.stringify(result.local))
 sessionStorage.setItem(pendingKey,'1')
 clashShown='' // The page replaces the message with Saving, so an open question must be drawn again.
}
function clearPending(){
 for(const key of [pendingKey,baseKey,freshKey])sessionStorage.removeItem(key)
}
let clashShown=''
function showClash(clashes){
 const clash=clashes[0]
 const label=clash?JSON.stringify([clash,clashes.length]):''
 if(clash&&label===clashShown)return
 clashShown=label
 message.textContent=''
 message.classList.toggle('clash',Boolean(clash))
 if(!clash)return
 const {key,mine,theirs}=clash,task=mine||theirs
 const describe=t=>!t?'removed':[t.done?'completed':(t.taken ?? t.owner)?'taken over':'not taken over',t.due?'due '+t.due.split('-').reverse().join('-'):'no date',...(mine&&theirs&&(mine.company||'')!==(theirs.company||'')?[t.company||'no company']:[])].join(', ')
 const text=document.createElement('span')
 text.textContent='“'+task.name+'”'+(task.period?' ('+task.period+')':'')+' was also changed elsewhere. Your version: '+describe(mine)+'. Saved version: '+describe(theirs)+'.'+(clashes.length>1?' '+(clashes.length-1)+' more to check after this.':'')
 message.append(text)
 for(const [caption,keepMine] of [['Use mine',true],['Use theirs',false]]){
  const button=document.createElement('button')
  button.type='button';button.className='btn';button.textContent=caption
  button.onclick=()=>{
   // Accepting the saved version as the new base makes my version an ordinary edit again.
   sessionStorage.setItem(baseKey,JSON.stringify(calendarMerge.replace(readTasks(baseKey),key,theirs)))
   if(!keepMine)sessionStorage.setItem(calendarKey,JSON.stringify(calendarMerge.replace(readTasks(calendarKey),key,theirs)))
   showClash([])
   redrawCalendar()
   message.textContent='Saving…'
   syncCalendar()
  }
  message.append(button)
 }
 // The question sits at the top of the page. Bring it into view for someone further down.
 if(!taskDialogOpen())message.scrollIntoView({block:'center'})
}
let syncAgain=false
async function syncCalendar(){
 if(synchronising){syncAgain=true;return}
 synchronising=true
 syncAgain=false
 let retry=0
 try{
  const cloud=await calendarRequest({})
  const value=sessionStorage.getItem(calendarKey)
  const dirty=!calendarReadOnly && sessionStorage.getItem(pendingKey)
  if(!dirty){
   if(!taskDialogOpen()){
    sessionStorage.setItem(revisionKey,cloud.revision)
    if(JSON.stringify(cloud.tasks)!==value){
     sessionStorage.setItem(calendarKey,JSON.stringify(cloud.tasks))
     redrawCalendar()
    }
   }
   showClash([])
   message.textContent=''
   return
  }
  const mine=JSON.parse(value||'[]')
  const base=sessionStorage.getItem(baseKey)?readTasks(baseKey)
   :Number(sessionStorage.getItem(revisionKey))===cloud.revision?cloud.tasks
   :calendarMerge.unknownBase(mine,cloud.tasks)
  const result=calendarMerge.rebase(base,mine,cloud.tasks)
  if(result.applied){
   const saved=await calendarRequest({tasks:result.tasks,revision:cloud.revision})
   if(saved.conflict){retry=500;return}
   cloud.revision=saved.revision
  }
  // Another tab may have finished the same edits while this one was waiting.
  if(!sessionStorage.getItem(pendingKey))return
  sessionStorage.setItem(revisionKey,cloud.revision)
  const edited=sessionStorage.getItem(calendarKey)!==value
  if(edited||taskDialogOpen()){
   // The page still shows my list. Keep it, and remember which parts of it are now saved.
   if(!edited&&!result.clashes.length)clearPending()
   else{
    let settled=mine
    for(const {key} of result.clashes)settled=calendarMerge.replace(settled,key,calendarMerge.get(result.base,key))
    sessionStorage.setItem(baseKey,JSON.stringify(settled))
   }
   if(edited)retry=100
  }else{
   sessionStorage.setItem(calendarKey,JSON.stringify(result.local))
   if(result.clashes.length)sessionStorage.setItem(baseKey,JSON.stringify(result.base))
   else clearPending()
   if(JSON.stringify(result.local)!==value)redrawCalendar()
  }
  showClash(result.clashes)
  if(!result.clashes.length)message.textContent=edited?'Saving…':''
 }catch{showClash([]);message.textContent='Local copy · Sync pending'}
 finally{
  synchronising=false
  if(retry||syncAgain)setTimeout(syncCalendar,retry||50)
 }
}
window.addEventListener('DOMContentLoaded',()=>{mountCalendar();syncCalendar()})
setInterval(()=>{
 if(indiaYear()!==initialYear && cycle===initialYear && !document.querySelector('#task-dialog[open]'))switchYear(indiaYear())
 else if(!document.hidden)syncCalendar()
},60000)
