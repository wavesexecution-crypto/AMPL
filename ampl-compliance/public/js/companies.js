const companies = ['AMPL Capital Ltd.', 'AMPL Asset Management', 'AMPL Capital Advisors', 'AMPL Wealth Management']
let companyFilter = 'All companies'
function taskCompany(task) {
  return companies.includes(task.company) ? task.company : 'No company'
}
function matchesCompany(task) {
  return companyFilter === 'All companies' || taskCompany(task) === companyFilter
}
function companyMenu(value, label) {
  const menu = document.createElement('select')
  menu.className = 'company-menu'
  menu.setAttribute('aria-label', label)
  menu.add(new Option('No company', ''))
  for (const name of companies) menu.add(new Option(name, name))
  menu.value = companies.includes(value) ? value : ''
  return menu
}
function companyBar(tasks, render) {
  const group = document.createElement('div')
  group.className = 'company-bar'
  group.setAttribute('role', 'group')
  group.setAttribute('aria-label', 'Filter by company')
  for (const name of ['All companies', ...companies, 'No company']) {
    const button = document.createElement('button')
    button.type = 'button'
    button.setAttribute('aria-pressed', name === companyFilter)
    button.textContent = name
    const count = document.createElement('span')
    count.textContent = name === 'All companies' ? tasks.length : tasks.filter(t => taskCompany(t) === name).length
    button.append(count)
    button.onclick = () => {
      companyFilter = name
      render()
      document.querySelector('.company-bar [aria-pressed=true]').focus({preventScroll:true})
    }
    group.append(button)
  }
  return group
}
