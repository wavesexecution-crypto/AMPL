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
  records.innerHTML = '<div class="record"><span>Task</span><span>Status</span><span>Expected date</span><span>Due date</span><span>Overdue by</span></div>'
  if (!tasks.length) records.textContent = 'No tasks for this selection.'
  tasks.sort((a,b)=>Number(a.done)-Number(b.done) || (a.due||'9999').localeCompare(b.due||'9999'))
  for (const t of tasks) {
    const row = document.createElement('div')
    row.className = 'record'
    row.innerHTML = '<strong></strong><span class="state"></span><time data-label="Expected date"></time><time data-label="Due date"></time><span data-label="Overdue by"></span>'
    const [name,status,expected,date,overdue] = row.children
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
    records.append(row)
  }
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
