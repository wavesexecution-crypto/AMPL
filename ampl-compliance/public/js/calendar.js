const calendarEntries=[]
function loadCalendarTasks(){return JSON.parse(sessionStorage.getItem(calendarKey)||'[]')}
function calendarDetails(node,t){
  if(!t.frequency) return
  const meta=document.createElement('small')
  meta.className='calendar-meta'
  meta.textContent=[t.frequency,t.period,t.reg].filter(Boolean).join(' · ')
  node.append(meta)
  if(!/^\d{1,2}-[A-Za-z]{3}-\d{4}$/.test(t.trigger)){
    const trigger=document.createElement('small')
    trigger.className='calendar-trigger'
    trigger.textContent=t.trigger
    node.append(trigger)
  }
  meta.title=t.rule
}
