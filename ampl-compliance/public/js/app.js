const el = selector => document.querySelector(selector)
el('#side-foot-date').textContent = new Date().toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric'})
const pages = {
  overview: [],
  register: ['Compliance register','Obligations','No records connected','This register will show each obligation, its owner, due date and status.'],
  documents: ['Documents','Supporting records','No documents connected','Filing receipts and other supporting documents will appear here.'],
  calendar: ['Compliance calendar','Schedule','No dates connected','Scheduled obligations will appear here by due date.']
}
let period = 'All', filing = 'All filings'
const priorities = {'All':'','Overdue':'Overdue','Today':'Due today','Within 48 hrs':'Due soon','Upcoming':'On track'}
function taskRange() {
  const now = new Date()
  const today = Date.UTC(now.getFullYear(),now.getMonth(),now.getDate())
  return {today,includes:due=>period==='All' || (!!due && deadlineState(today,Date.parse(due))===priorities[period])}
}
function updateUrgency(){
  const {today}=taskRange()
  document.querySelectorAll('.tasks .deadline[data-due]').forEach(button=>{
    const due=Date.parse(button.dataset.due)
    if(!Number.isFinite(due)) return
    const expected=due-3*86400000
    const state=deadlineState(today,due)
    button.dataset.state=state
    button.title=state+' · Expected '+new Date(expected).toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'})
    button.setAttribute('aria-description',button.title)
  })
}
let currentDay = taskRange().today
setInterval(()=>{
  const today=taskRange().today
  if(currentDay===today || el('#task-dialog')?.open) return
  currentDay=today
  el('#side-foot-date').textContent=new Date().toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric'})
  if(el('#task-list')) showTasks()
},60000)
function render() {
  const route = location.hash.slice(1)
  const page = Object.hasOwn(pages,route) ? route : 'overview'
  document.querySelectorAll('#nav a').forEach(link => {
    const selected = link.dataset.page === page
    link.classList.toggle('active',selected)
    if(selected) link.setAttribute('aria-current','page')
    else link.removeAttribute('aria-current')
  })
  if (page === 'documents') return showDocuments()
  if (page === 'overview') {
    showTasks()
    return
  }
  const [title,heading,empty,detail] = pages[page]
  el('#view').innerHTML = '<h1>'+title+'</h1>' +
    '<section class="card"><h3>'+heading+'</h3><div class="empty"><strong>'+empty+'</strong>'+detail+'</div></section>'
}
window.addEventListener('hashchange',render)
const taskKey = calendarKey
function showTasks() {
  const tasks = loadCalendarTasks()
  for (const task of tasks) {
    if ('owner' in task) {
      task.taken = Boolean(task.owner)
      delete task.owner
    }
  }
  const range = taskRange()
  el('#view').innerHTML = `
    <section class="card tasks">
      <div class="task-heading"><h3>Task list</h3>
        <div id="period" role="group" aria-label="Filter by urgency">
          ${Object.keys(priorities).map(option=>`<button type="button" aria-pressed="${option===period}">${option}</button>`).join('')}
        </div>
        <button id="new-task" class="btn primary" aria-haspopup="dialog">+ Add task</button>
      </div>
      <div id="calendar-filter"><span id="frequency-label">Frequency</span>
      <div id="filing" role="group" aria-labelledby="frequency-label">
        ${['All filings','Quarterly','Half-yearly','Annual'].map(value=>`<button type="button" aria-pressed="${filing===value}">${value}</button>`).join('')}
      </div><button class="btn" id="undated" aria-pressed="${period==='Needs date'}">Needs date</button>
      <small>${fiscalLabel(cycle)} · Working calendar · Confirm applicability and event dates before filing.</small></div>
      <dialog id="task-dialog" aria-labelledby="task-title">
        <form id="add-task">
          <header><h2 id="task-title">Add task</h2><button type="button" aria-label="Close" id="close-task">×</button></header>
          <label>Task name<input name="task" required maxlength="240" autofocus placeholder="What needs to be done?"></label>
          <section aria-label="Deadline date">
            <header><strong>Deadline date</strong><output id="chosen-date">Select a date</output></header>
            <div id="shortcuts"><button type="button">Today</button><button type="button">Tomorrow</button><button type="button">In 7 days</button></div>
            <div id="picker">
              <header><button type="button" aria-label="Previous month">‹</button><strong id="month" aria-live="polite"></strong><button type="button" aria-label="Next month">›</button></header>
              <div id="dates"></div>
            </div>
          </section>
          <footer><button type="button" id="cancel-task" class="btn">Cancel</button>
          <button class="btn primary" type="submit">Add task</button></footer>
        </form>
      </dialog>
      <div class="task-columns"><span>Task</span><span>Action</span><span>Due date</span><span>Remove</span></div>
      <ul id="task-list"></ul>
      <p id="task-status" aria-live="polite"></p>
    </section>`
  for (const [id,title,empty] of [['taken','Taken over','No tasks taken over yet'],['completed','Completed','No completed tasks yet']]) {
    const section = document.createElement('section')
    section.className = 'card tasks'
    section.innerHTML = `<div class="task-heading"><h3>${title}</h3><small></small></div>
      <ul class="task-rows" id="${id}"></ul><p class="list-empty">${empty}</p>`
    const columns = el('.task-columns').cloneNode(true)
    if (id === 'taken') columns.children[1].textContent = 'Progress'
    else { columns.children[2].remove(); columns.children[1].remove() }
    section.querySelector('ul').before(columns)
    el('#view').append(section)
  }
  el('.tasks').prepend(companyBar(tasks, showTasks))
  el('#filing').onclick=e=>{
    const button=e.target.closest('button')
    if(!button || button.textContent===filing) return
    filing=button.textContent
    showTasks()
    el('#filing [aria-pressed=true]').focus({preventScroll:true})
  }
  el('#undated').onclick=()=>{period=period==='Needs date'?'All':'Needs date';showTasks()}
  el('#period').onclick = event => {
    const button = event.target.closest('button')
    if (!button || button.textContent === period) return
    period = button.textContent
    showTasks()
    el('#period [aria-pressed=true]').focus({preventScroll:true})
  }
  const form = el('#add-task')
  const popup = el('#task-dialog')
  const company = companyMenu(companyFilter, 'Company')
  const companyLabel = document.createElement('label')
  companyLabel.append('Company', company)
  form.querySelector('section').before(companyLabel)
  let due, month
  const format = date => date.toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric'})
  function choose(day) {
    due = day
    month = new Date(day.getFullYear(), day.getMonth(), 1)
    el('#chosen-date').textContent = format(day)
    drawDates()
  }
  function drawDates() {
    el('#month').textContent = month.toLocaleDateString('en-GB',{month:'long',year:'numeric'})
    const grid = el('#dates')
    grid.innerHTML = 'Mo Tu We Th Fr Sa Su'.split(' ').map(d => '<span>'+d+'</span>').join('')
    const y = month.getFullYear(), m = month.getMonth()
    for (let i=1; i<=new Date(y,m+1,0).getDate(); i++) {
      const day = new Date(y,m,i)
      const button = document.createElement('button')
      button.type = 'button'
      button.textContent = i
      button.setAttribute('aria-label', format(day))
      button.setAttribute('aria-pressed', String(!!due && format(day)===format(due)))
      if (i===1) button.style.gridColumnStart = (month.getDay()+6)%7+1
      if (format(day)===format(new Date())) button.setAttribute('aria-current','date')
      button.onclick = () => { choose(day); grid.querySelector('[aria-pressed=true]').focus() }
      grid.append(button)
    }
  }
  el('#close-task').onclick = () => popup.close()
  form.querySelectorAll('#picker header button').forEach((btn,i) => {
    btn.onclick = () => { month.setMonth(month.getMonth() + (i ? 1 : -1)); drawDates() }
  })
  form.querySelectorAll('#shortcuts button').forEach((btn,i) => {
    btn.onclick = () => {
      const day = new Date()
      day.setDate(day.getDate()+[0,1,7][i])
      choose(day)
    }
  })
  let editing = null
  el('#new-task').onclick = () => openTask(null)
  function openTask(index) {
    editing = index
    const current = tasks[index]
    el('#task-title').textContent = current ? 'Change due date' : 'Add task'
    form.querySelector('[type=submit]').textContent = current ? 'Save date' : 'Add task'
    form.elements.task.readOnly = !!current
    form.reset()
    companyLabel.hidden = !!current
    companyLabel.style.display = current ? 'none' : 'grid'
    company.value = companies.includes(companyFilter) ? companyFilter : ''
    due = null
    month = new Date()
    month.setDate(1)
    el('#chosen-date').textContent = 'Select a date'
    drawDates()
    if (current) {
      form.elements.task.value = current.name
      if (current.due) choose(new Date(current.due+'T12:00:00'))
    }
    popup.showModal()
    popup.scrollTop = 0
  }
  el('#cancel-task').onclick = () => popup.close()
  form.elements.task.pattern = '.*\\S.*'
  function save() {
    sessionStorage.setItem(taskKey, JSON.stringify(tasks))
    sessionStorage.setItem(taskKey+'-pending','1')
    message.textContent='Saving…'
    syncCalendar()
    showTasks()
  }
  form.onsubmit = event => {
    event.preventDefault()
    const name = form.elements.task.value.trim()
    if (!name) return
    if (!due) {
      el('#chosen-date').textContent = 'Choose a deadline'
      el('#shortcuts button').focus()
      return
    }
    const deadline = [due.getFullYear(),String(due.getMonth()+1).padStart(2,'0'),String(due.getDate()).padStart(2,'0')].join('-')
    if (editing === null) tasks.push({name, company:company.value, due:deadline, done:false})
    else tasks[editing].due = deadline
    popup.close()
    save()
    if (editing === null) el('#new-task').focus()
    else el('[data-task-index="' + editing + '"] .deadline')?.focus()
  }
  tasks.forEach((task,index) => {
    if (!matchesCompany(task)) return
    if (!task.taken && !task.done && ((filing!=='All filings' && task.frequency!==filing) || (period==='Needs date' ? !!task.due : !range.includes(task.due)))) return
    const row = document.createElement('li')
    row.innerHTML = '<label><input type="checkbox"><span></span></label><button class="claim" type="button">Take over</button><button class="deadline" type="button" aria-haspopup="dialog"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v4m10-4v4M3 10h18"/></svg></button><button class="remove" type="button">Remove</button>'
    const taskText=document.createElement('span')
    taskText.className='task-copy'
    taskText.textContent=task.name
    calendarDetails(taskText,task)
    const meta=taskText.querySelector('.calendar-meta')
    if(meta){
      meta.replaceChildren()
      const badge=document.createElement('span')
      badge.className='frequency-tag'
      badge.dataset.frequency=task.frequency
      badge.textContent=task.frequency
      meta.append(badge)
      for(const [value,path] of [
        [task.period,'M5 5h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2ZM7 3v4m10-4v4M3 10h18'],
        [task.reg,'M5 3h10l4 4v14H5zM14 3v5h5M9 12h6m-6 4h5']
      ]){
        if(!value) continue
        const detail=document.createElement('span')
        detail.innerHTML=`<svg aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"><path d="${path}"/></svg>`
        detail.append(value.replace(/ *[|] */g,' · ').replace(/([A-Za-z])-([A-Za-z]{3} )/g,'$1–$2'))
        meta.append(detail)
      }
    }
    row.querySelector('span').append(taskText)
    const check = row.querySelector('input')
    check.checked = task.done
    check.onchange = () => { task.done = check.checked; save() }
    const date = row.querySelector('.deadline')
    const caption = task.due ? format(new Date(task.due+'T12:00:00')) : 'Set date'
    date.append(caption)
    date.dataset.due = task.due || ""
    date.setAttribute('aria-label','Change due date for '+task.name+', '+caption)
    date.onclick = () => openTask(index)
    const claim = row.querySelector('.claim')
    claim.onclick = () => {
      task.taken = !task.taken
      save()
    }
    row.querySelector('.remove').onclick = () => {
      if (confirm('Remove this task?')) { tasks.splice(index,1); save() }
    }
    if (!task.done) {
      const title = row.querySelector('label span')
      title.className = 'unassigned-title'
      row.querySelector('label').replaceWith(title)
    }
    if (task.taken && !task.done) {
      const done = document.createElement('button')
      done.type = 'button'
      done.className = 'claim assigned done'
      done.textContent = 'Done'
      done.onclick = () => {
        task.done = true
        save()
      }
      claim.replaceWith(done)
      claim.innerHTML = '<svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M9 4 3 10l6 6M3 10h11a6 6 0 0 1 6 6v3"/></svg>Release task'
      claim.title = 'Return to task list'
      claim.className = 'release-task'
      row.querySelector('.unassigned-title').append(claim)
    }
    const assignment = companyMenu(task.company, 'Company for '+task.name)
    assignment.onchange = () => {
      task.company = assignment.value
      save()
    }
    if (task.done) {
      const wrapper = document.createElement('div')
      const label = row.querySelector('label')
      label.replaceWith(wrapper)
      wrapper.append(label, assignment)
    }
    else taskText.append(assignment)
    row.dataset.taskIndex = index
    if (task.done) { claim.remove(); date.remove() }
    el(task.done ? '#completed' : task.taken ? '#taken' : '#task-list').append(row)
  })
  const deadlineKey = row => tasks[row.dataset.taskIndex].due || '9999-12-31'
  for (const list of [el('#task-list'), el('#taken')]) {
    const rows = Array.from(list.children)
    rows.sort((a,b) => deadlineKey(a).localeCompare(deadlineKey(b)))
    list.append(...rows)
  }
  for (const list of document.querySelectorAll('.task-rows')) {
    const count = list.children.length
    list.previousElementSibling.hidden = !count
    list.nextElementSibling.hidden = !!count
    list.parentElement.querySelector('small').textContent = count
  }
  const available = el('#task-list').children.length
  el('#task-status').textContent = available ? available + (available === 1 ? ' task available' : ' tasks available') : 'No unassigned tasks'
  mountCalendar()
  updateUrgency()
}

render()
