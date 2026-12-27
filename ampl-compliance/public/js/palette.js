;(()=>{
  const key='ampl-priority-colours'
  const levels=[
    ['Overdue','Overdue','#000000'],
    ['Today','Due today','#df5147'],
    ['Within 48 hrs','Due soon','#eabe18'],
    ['Upcoming','On track','#22a36a']
  ]
  const ranges=['1+ days past due','0 days left','1 to 2 days left','3+ days left']
  const legend=document.querySelector('.day-key')
  if(legend) levels.forEach(([label],i)=>{
    const entry=document.createElement('span')
    entry.textContent=label+' \u00b7 '+ranges[i]
    legend.append(entry)
  })
  const read=()=>JSON.parse(localStorage.getItem(key)||'{}')
  const style=document.createElement('style')
  document.head.append(style)
  const toggle=document.querySelector('#palette-toggle')
  const panel=document.querySelector('#palette')
  function paint(values,commit=true){
    const css=levels.map(([label,state,base],i)=>{
      const color=/^#[0-9a-f]{6}$/i.test(values[state])?values[state]:base
      if(legend && commit) legend.children[i].style.setProperty('--dot',color)
      if(toggle) {
        if(commit) toggle.querySelectorAll('i')[i].style.background=color
        if(!commit || !panel.matches(':popover-open')){
        panel.querySelectorAll('.editor')[i].sync(color)
        panel.querySelectorAll('code')[i].textContent=color.toUpperCase()
        panel.querySelectorAll('.colour-row i')[i].style.background=color
        panel.querySelectorAll('.choices')[i].querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.color===color)))
      }
      }
      const channels=color.slice(1).match(/../g).map(x=>parseInt(x,16)/255).map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4)
      const ink=channels[0]*.2126+channels[1]*.7152+channels[2]*.0722>.179?'#000':'#fff'
      const selector='[data-state="'+state+'"]'
      return `#period button:nth-child(${i+2}){--dot:${color}}
        #view .tasks li:has(.deadline${selector}) .unassigned-title{border-left-color:${color}}
        ${color===base?'':`
        #period button:nth-child(${i+2})[aria-pressed=true]{background:${color};color:${ink}}
        #period button:nth-child(${i+2})[aria-pressed=true]::before{background:currentColor}
        #view .deadline${selector},#records .record${selector}{--mark:${color};--tint:${color};--tone:${ink}}
        #records .record${selector} time[data-label="Due date"]::before{color:${ink}}`}`
    }).join('\n')
    if(commit) style.textContent=css
  }
  if(toggle){
    let draft={}
    const rows=panel.querySelector('section')
    levels.forEach(([label,state],index)=>{
      toggle.querySelector('span').append(document.createElement('i'))
      const row=document.createElement('div')
      row.innerHTML=`<button class="colour-row" aria-expanded="false" aria-controls="choices-${state.replace(' ','-')}"><i></i><span>${label}<small>${ranges[index]}</small></span><code></code></button><div hidden class="choices" id="choices-${state.replace(' ','-')}"><div class="editor"><div class="hex-line"><i></i><span>Custom colour</span><input class="hex" aria-label="${label} hex code" maxlength="7" spellcheck="false"></div>${['Hue','Saturation','Lightness'].map((name,i)=>`<label>${name}<input type="range" max="${i?100:360}" step="0.1"></label>`).join('')}</div></div>`
      rows.append(row)
      const choices=row.lastChild
      const head=row.firstChild
      head.onclick=()=>{
        const opening=choices.hidden
        rows.querySelectorAll('.choices').forEach(c=>{c.hidden=true;c.previousSibling.setAttribute('aria-expanded','false')})
        choices.hidden=!opening
        head.setAttribute('aria-expanded',String(opening))
      }
      function change(color){
        draft[state]=color
        paint(draft,false)
      }
      const shades={'Black':'000000','Red':'df5147','Yellow':'eabe18','Green':'22a36a','Teal':'008578','Blue':'3478ce','Slate':'475569','Coral':'fa805d','Orange':'e68a19','Mint':'56c6a9','Purple':'805ad5','Pink':'ce4086'}
      for(const [name,hex] of Object.entries(shades)){
        const swatch=document.createElement('button')
        swatch.title=name
        swatch.setAttribute('aria-label',name)
        swatch.dataset.color='#'+hex
        swatch.style.setProperty('--paint','#'+hex)
        swatch.onclick=()=>change('#'+hex)
        choices.insertBefore(swatch,choices.lastChild)
      }
      const editor=choices.querySelector('.editor')
      const hex=editor.querySelector('.hex')
      const sliders=[...editor.querySelectorAll('[type=range]')]
      let dragging=false
      editor.sync=color=>{
        hex.value=color.toUpperCase()
        hex.removeAttribute('aria-invalid')
        editor.querySelector('i').style.background=color
        if(!dragging){
          const [r,g,b]=color.slice(1).match(/../g).map(v=>parseInt(v,16)/255)
          const max=Math.max(r,g,b),min=Math.min(r,g,b),delta=max-min,l=(max+min)/2
          const h=delta===0?0:max===r?(g-b)/delta:max===g?2+(b-r)/delta:4+(r-g)/delta
          sliders[0].value=(h*60+360)%360
          sliders[1].value=delta?100*delta/(1-Math.abs(2*l-1)):0
          sliders[2].value=l*100
        }
        const [h,s,l]=sliders.map(x=>x.value)
        sliders[1].style.background='linear-gradient(90deg,hsl('+h+' 0% '+l+'%),hsl('+h+' 100% '+l+'%))'
        sliders[2].style.background='linear-gradient(90deg,#000,hsl('+h+' '+s+'% 50%),#fff)'
      }
      hex.oninput=()=>{
        const color=hex.value.replace(/^#/,'')
        if(/^[a-f0-9]{6}$/i.test(color)) change('#'+color.toLowerCase())
        else hex.setAttribute('aria-invalid','true')
      }
      hex.onblur=()=>{if(hex.hasAttribute('aria-invalid')) editor.sync(head.querySelector('code').textContent)}
      sliders.forEach(input=>input.oninput=()=>{
        const [h,s,l]=sliders.map(x=>Number(x.value))
        const channel=n=>{
          const k=(n+h/30)%12
          const v=l/100-s/100*Math.min(l/100,1-l/100)*Math.max(-1,Math.min(k-3,9-k,1))
          return Math.round(v*255).toString(16).padStart(2,'0')
        }
        dragging=true
        change('#'+[0,8,4].map(channel).join(''))
        dragging=false
      })
    })
    panel.querySelector('#reset-colours').onclick=()=>{draft={};paint(draft,false)}
    panel.querySelector('footer .primary').onclick=()=>{
      localStorage.setItem(key,JSON.stringify(draft))
      paint(draft)
    }
    panel.onbeforetoggle=e=>{
      if(e.newState==='open'){draft=read();paint(draft,false)}
      if(e.newState==='closed') rows.querySelectorAll('.choices').forEach(c=>{c.hidden=true;c.previousSibling.setAttribute('aria-expanded','false')})
    }
    panel.ontoggle=()=>toggle.setAttribute('aria-expanded',String(panel.matches(':popover-open')))
  }
  window.addEventListener('storage',e=>{if(!e.key||e.key===key)paint(read())})
  paint(read())
})()
