const key = 'ampl-compliance-tasks'
function refresh() {
  const all = loadCalendarTasks()
  const groups = document.querySelector('#groups')
  if (groups.dataset.snapshot !== JSON.stringify(all.map(taskCompany)) || groups.querySelector('[aria-pressed=true]')?.firstChild.textContent !== companyFilter) {
    groups.dataset.snapshot = JSON.stringify(all.map(taskCompany))
    groups.replaceChildren(companyBar(all, refresh))
  }
  const tasks = all.filter(matchesCompany)
  const today = new Date()
  const day = 86400000
  const midnight = Date.UTC(today.getFullYear(),today.getMonth(),today.getDate())
  const format = new Intl.DateTimeFormat('en-GB',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'})
  document.querySelector('#side-foot-date').textContent = format.format(midnight)
  const daysLate = t => t.done || !t.due ? 0 : Math.max(0,(midnight-Date.parse(t.due))/day)
  const count = fn => tasks.filter(fn).length
  document.querySelector('#summary').textContent = [
    count(t=>!t.done && !(t.taken ?? t.owner))+' unassigned',
    count(t=>!t.done && (t.taken ?? t.owner))+' in progress',
    count(t=>t.done)+' completed',
    count(daysLate)+' overdue'
  ].join('   ·   ')
  const records = document.querySelector('#records')
  const focused = [...records.querySelectorAll('button')].indexOf(document.activeElement)
  records.innerHTML = '<div class="record"><span>Task</span><span>Status</span><span>Expected date</span><span>Due date</span><span>Overdue by</span><span>Actions</span></div>'
  if (!tasks.length) records.textContent = 'No tasks for this selection.'
  tasks.sort((a,b)=>Number(a.done)-Number(b.done) || (a.due||'9999').localeCompare(b.due||'9999'))
  for (const t of tasks) {
    const row = document.createElement('div')
    row.className = 'record'
    row.innerHTML = '<strong></strong><span class="state"></span><time data-label="Expected date"></time><time data-label="Due date"></time><span data-label="Overdue by"></span><div class="row-actions"></div>'
    const [name,status,expected,date,overdue,actions] = row.children
    name.textContent = t.name
    calendarDetails(name,t)
    if (t.company) {
      const company = document.createElement('small')
      company.className = 'calendar-meta'
      company.textContent = taskCompany(t)
      name.append(company)
    }
    status.textContent = t.done ? 'Completed' : (t.taken ?? t.owner) ? 'In progress' : 'Unassigned'
    if (!t.done) status.classList.add((t.taken ?? t.owner) ? 'active-task' : 'waiting')
    const due = Date.parse(t.due)
    expected.textContent = Number.isFinite(due) ? format.format(due - 3*day) : '—'
    date.textContent = Number.isFinite(due) ? format.format(due) : 'Needs date'
    if (!t.done && Number.isFinite(due)) {
      row.dataset.state = deadlineState(midnight,due)
      date.title = row.dataset.state
      date.setAttribute('aria-description',row.dataset.state)
    }
    const days = daysLate(t)
    overdue.textContent = days ? days + (days === 1 ? ' day' : ' days') : '—'
    if (days) overdue.className = 'late'
    addActions(actions,t)
    records.append(row)
  }
  if (focused >= 0) records.querySelectorAll('button')[focused]?.focus({preventScroll:true})
}

// Key order differs between Neon and the browser, so compare sorted entries.
const sameTask = (a,b) => [a,b].map(t => JSON.stringify(Object.entries(t).sort(([x],[y]) => x < y ? -1 : 1))).reduce((x,y) => x === y)

// Applies one change to the latest saved calendar, never to an old copy, so nobody else's edits are lost.
async function editCalendar(task,change) {
  const status = document.querySelector('#edit-status'), records = document.querySelector('#records')
  while (synchronising) await new Promise(done => setTimeout(done,50))
  synchronising = true
  records.inert = true
  status.textContent = ''
  try {
    for (let attempt = 0; attempt < 4; attempt++) {
      const latest = await calendarRequest({})
      const index = task ? latest.tasks.findIndex(t => sameTask(t,task)) : -1
      if (task && index < 0) {
        sessionStorage.setItem(calendarKey,JSON.stringify(latest.tasks))
        return 'Someone else just changed this task. The latest version is shown now. Check it and try again.'
      }
      change(latest.tasks,index)
      const saved = await calendarRequest({tasks:latest.tasks,revision:latest.revision})
      if (saved.conflict) continue
      sessionStorage.setItem(calendarKey,JSON.stringify(latest.tasks))
      sessionStorage.setItem(calendarKey+'-revision',saved.revision)
      return ''
    }
    return 'Others are saving right now. Your change was not saved. Try again.'
  } catch { return 'Your change may not have been saved. Check your connection, reload and look at the task.' }
  finally { synchronising = false; records.inert = false }
}
async function quickEdit(task,change) {
  const problem = await editCalendar(task,change)
  refresh()
  document.querySelector('#edit-status').textContent = problem
}
function addActions(box,t) {
  const taken = t.taken ?? t.owner
  const set = values => () => quickEdit(t,(tasks,i) => { Object.assign(tasks[i],values); if ('taken' in values) delete tasks[i].owner })
  const buttons = t.done ? [['Reopen',set({done:false})]]
    : taken ? [['Done',set({done:true})],['Release',set({taken:false})]]
    : [['Take over',set({taken:true})]]
  buttons.push(['Edit',() => openTask(t)],['Remove',() => { if (confirm('Remove this task?')) quickEdit(t,(tasks,i) => tasks.splice(i,1)) }])
  for (const [label,action] of buttons) {
    const button = document.createElement('button')
    button.type = 'button'
    button.textContent = label
    button.setAttribute('aria-label',label+': '+t.name)
    if (label === 'Remove') button.className = 'remove'
    button.onclick = action
    box.append(button)
  }
}
const popup = document.querySelector('#task-dialog'), taskForm = popup.querySelector('form')
for (const name of companies) taskForm.elements.company.add(new Option(name, name))
let editing = null
function openTask(task) {
  editing = task
  taskForm.reset()
  popup.querySelector('h2').textContent = task ? 'Edit task' : 'Add task'
  popup.querySelector('[role=alert]').textContent = ''
  if (task) for (const field of ['name','company','due','frequency','period','reg','trigger']) taskForm.elements[field].value = task[field] || ''
  else if (companies.includes(companyFilter)) taskForm.elements.company.value = companyFilter
  taskForm.elements.due.required = !task
  popup.showModal()
}
document.querySelector('#new-task').onclick = () => openTask(null)
document.querySelector('#cancel-task').onclick = () => popup.close()
taskForm.onsubmit = async event => {
  event.preventDefault()
  const save = popup.querySelector('[type=submit]')
  if (save.disabled) return
  const values = Object.fromEntries([...new FormData(taskForm)].map(([k,v]) => [k,v.trim()]))
  const before = editing || {}
  // Store only what changed, so untouched fields keep their exact saved value.
  const changes = Object.fromEntries(Object.entries(values).filter(([k,v]) => v !== (before[k] || '')))
  if (editing && !Object.keys(changes).length) return popup.close()
  save.disabled = true
  const problem = await editCalendar(editing,(tasks,i) => editing ? Object.assign(tasks[i],changes) : tasks.push({id:'task-'+crypto.randomUUID(),done:false,...changes}))
  save.disabled = false
  refresh()
  if (problem.startsWith('Someone else')) { popup.close(); document.querySelector('#edit-status').textContent = problem }
  else if (problem) popup.querySelector('[role=alert]').textContent = problem
  else popup.close()
}
window.addEventListener('storage',refresh)
window.addEventListener('pageshow',refresh)
setInterval(refresh,60000)
refresh()

const el = selector => document.querySelector(selector)
function adminRoute() {
  const search = location.hash === '#documents'
  el('#home-panel').hidden = search
  el('#view').hidden = !search
  for (const link of document.querySelectorAll('#nav a')) {
    const active = link.dataset.page === (search ? 'documents' : 'overview')
    link.classList.toggle('active',active)
    if (active) link.setAttribute('aria-current','page')
    else link.removeAttribute('aria-current')
  }
  if (search && !el('#library')) showDocuments()
  if (!search) refresh()
  window.scrollTo(0,0)
}
window.addEventListener('hashchange',adminRoute)
adminRoute()
