const el=id=>document.getElementById(id)
document.querySelectorAll('main form[method=post]').forEach(f=>f.onsubmit=e=>!!e.submitter && confirm(e.submitter.textContent+'?'))
if(el('search')){
 let page=0,rows=[...document.querySelectorAll('#register tr')]
 function show(){
  let matches=rows.filter(r=>r.textContent.toLowerCase().includes(el('search').value.toLowerCase()))
  rows.forEach(r=>r.hidden=true)
  matches.slice(page*12,page*12+12).forEach(r=>r.hidden=false)
  el('count').textContent=matches.length?matches.length+' records · Page '+(page+1):'No matching records'
  el('prev').disabled=!page
  el('next').disabled=(page+1)*12>=matches.length
 }
 el('search').oninput=()=>{page=0;show()}
 el('sort').onclick=()=>{rows.reverse().forEach(r=>r.parentNode.append(r));show()}
 el('prev').onclick=()=>{page--;show()}
 el('next').onclick=()=>{page++;show()}
 show()
}
document.querySelectorAll('[data-record]').forEach(b=>b.onclick=()=>{el('search').value=b.dataset.record;el('search').dispatchEvent(new Event('input'));el('search').scrollIntoView({block:'center'})})
function openThread(){
 if(!/^#mail-\d+$/.test(location.hash))return
 const thread=el(location.hash.slice(1))
 if(!thread)return
 el('search').value=thread.closest('tr').cells[0].textContent.trim()
 el('search').dispatchEvent(new Event('input'))
 thread.open=true
 thread.scrollIntoView({block:'start'})
}
window.addEventListener('hashchange',openThread)
openThread()
