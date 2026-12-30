// Merges calendar edits one task at a time. The same file is used by the office and online dashboards.
const calendarMerge=(()=>{
  const tidy=t=>{
    const {owner,...rest}=t
    return JSON.stringify(Object.entries({...rest,taken:Boolean(owner ?? t.taken),done:Boolean(t.done)}).sort(([a],[b])=>a<b?-1:1))
  }
  const same=(a,b)=>a===b || Boolean(a && b && tidy(a)===tidy(b))
  // Tasks added before ids were introduced are matched by name and position among equal names.
  function index(tasks){
    const seen={},map=new Map()
    for(const t of tasks){
      const name=t.id?'id:'+t.id:'name:'+t.name
      seen[name]=(seen[name]||0)+1
      map.set(name+'#'+seen[name],t)
    }
    return map
  }
  function put(map,key,task){task?map.set(key,task):map.delete(key)}
  // base: what this browser started from. mine: what it has now. latest: what is saved.
  // tasks is safe to save. local and nextBase keep an unresolved clash pending, still showing my version.
  function rebase(base,mine,latest){
    const B=index(base),M=index(mine),L=index(latest)
    const tasks=new Map(L),local=new Map(L),nextBase=new Map(L),clashes=[]
    let applied=0
    for(const key of new Set([...B.keys(),...M.keys()])){
      const b=B.get(key),m=M.get(key),l=L.get(key)
      if(same(b,m)||same(l,m))continue
      put(local,key,m)
      if(same(b,l)){applied++;put(tasks,key,m);put(nextBase,key,m)}
      else{clashes.push({key,mine:m,theirs:l});put(nextBase,key,b)}
    }
    const list=map=>[...map.values()]
    return {tasks:list(tasks),local:list(local),base:list(nextBase),clashes,applied}
  }
  function replace(tasks,key,task){
    const map=index(tasks)
    put(map,key,task)
    return [...map.values()]
  }
  // Pending edits from before this version have no base, so every difference is a question for the person.
  function unknownBase(mine,latest){
    const L=index(latest)
    return [...index(mine)].map(([key,m])=>same(m,L.get(key))?m:{...m,unknownBase:true})
  }
  return {rebase,replace,unknownBase,get:(tasks,key)=>index(tasks).get(key)}
})()
