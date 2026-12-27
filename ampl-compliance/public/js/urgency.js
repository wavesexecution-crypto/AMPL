// Both arguments are calendar dates represented at UTC midnight.
function deadlineState(today, due) {
  const days = (due - today) / 86400000
  if (days < 0) return 'Overdue'
  if (days === 0) return 'Due today'
  return days <= 2 ? 'Due soon' : 'On track'
}
