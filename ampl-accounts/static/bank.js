const root=document.querySelector('main[data-entity]')
const pathFor=path=>'/api/mis/'+path+'?e='+encodeURIComponent(root.dataset.entity)
function display(node,text) {
 let output=node.nextElementSibling
 if(!output || output.tagName!=='PRE'){
  output=document.createElement('pre')
  node.after(output)
 }
 output.setAttribute('role','status')
 output.textContent=text
}
function preview(batch){
 return ['Batch #'+batch.id+' · '+batch.status+' · '+batch.rows.length+' rows',
 'Computed closing balance (paise) '+batch.computed,
 'Possible duplicate rows '+(batch.overlap_rows.join(', ')||'none'),
 ...batch.rows.map(r=>[r.source_row,r.day,r.narration,'Debit '+r.debit,'Credit '+r.credit,'Balance '+r.balance].join(' · '))].join('\n')
}
document.querySelectorAll('[data-read]').forEach(button=>button.onclick=async()=>{
 try{
  const result=await fetch(pathFor(button.dataset.read))
  const batch=await result.json()
  display(button,result.ok?preview(batch):batch.message)
 }catch{display(button,'Unable to load batch. Check your login.')}
})
document.querySelector('.panel').onsubmit=event=>{
 for(const el of event.target.querySelectorAll('select'))if(!el.value)el.disabled=true
}
document.querySelectorAll('form[data-path]').forEach(form=>form.onsubmit=async event=>{
 event.preventDefault()
 const formData=new FormData(form)
 const file=formData.has('file')
 const body=Object.fromEntries([...formData].filter(([,v])=>v!==''))
 if(body.version)body.version=Number(body.version)
 const headers={'X-CSRF-Token':root.dataset.csrf}
 if(!file)headers['Content-Type']='application/json'
 const button=form.querySelector('button')
 button.disabled=true
 try{
  const response=await fetch(pathFor(form.dataset.path),{method:'POST',headers,body:file?formData:JSON.stringify(body)})
  const data=await response.json()
  if(!response.ok){display(form,data.message||JSON.stringify(data));return}
  if(file){location.hash='batch-'+data.id}
  location.reload()
 }catch{display(form,'Check the batch status before retrying.')}
 finally{button.disabled=false}
})
const selected=document.getElementById(location.hash.slice(1))
if(selected?.matches('details.entry')){
 selected.open=true
 selected.querySelector('button[data-read]').click()
}
