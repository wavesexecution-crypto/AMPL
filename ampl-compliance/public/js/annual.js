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
async function syncCalendar(){
 if(synchronising)return
 synchronising=true
 const pending=calendarKey+'-pending',rev=calendarKey+'-revision'
 try{
  const cloud=await calendarRequest({})
  let value=sessionStorage.getItem(calendarKey)
  const dirty=!['admin','pilot-admin'].includes(signedAccount) && sessionStorage.getItem(pending)
  if(dirty && Number(sessionStorage.getItem(rev))!==cloud.revision){
    message.textContent='Sync conflict · Local edits preserved'
    return
  }
  if(dirty){
    const tasks=JSON.parse(value)
    const saved=await calendarRequest({tasks,revision:cloud.revision})
    if(saved.conflict){setTimeout(syncCalendar,500);return}
    sessionStorage.setItem(rev,saved.revision)
    if(sessionStorage.getItem(calendarKey)!==value){setTimeout(syncCalendar,100);return}
    sessionStorage.removeItem(pending)
    sessionStorage.removeItem(calendarKey+'-fresh')
  }else{
    sessionStorage.setItem(rev,cloud.revision)
    if(!document.querySelector('#task-dialog[open]') && JSON.stringify(cloud.tasks)!==value){
      sessionStorage.setItem(calendarKey,JSON.stringify(cloud.tasks))
      if(document.querySelector('#task-list'))showTasks()
      if(document.querySelector('#records'))refresh()
    }
  }
  message.textContent=''
 }catch{message.textContent='Local copy · Sync pending'}
 finally{synchronising=false}
}
window.addEventListener('DOMContentLoaded',()=>{mountCalendar();syncCalendar()})
setInterval(()=>{
 if(indiaYear()!==initialYear && cycle===initialYear && !document.querySelector('#task-dialog[open]'))switchYear(indiaYear())
 else if(!document.hidden)syncCalendar()
},60000)
