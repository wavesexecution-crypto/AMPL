const fs = require('node:fs')
const path = require('node:path')
const config = require('./config.cjs')
const logo = fs.readFileSync(path.join(__dirname,'../public/assets/ampl-mail.png')).toString('base64')
const escape = s => String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const date=d=>new Date(d).toLocaleDateString('en-GB',{month:'long',day:'numeric',year:'numeric',timeZone:'UTC'})
const tones={green:['#076446','#e1f5e9'],yellow:['#805100','#fff1bf'],red:['#ac2828','#ffebea'],black:['#fff','#191e20'],teal:['#006860','#dcf4ef']}
function message({title,subject,tag,tone,heading,body,rows=[],code,link,action,note}){
 const [color,tint]=tones[tone]
 const button=action && (link||link===undefined)?'<span style="display:inline-block;background:#007d73;border-radius:8px;padding:13px 20px;color:white;font-weight:bold">'+(link&&/^https:\/\//i.test(link)?'<a style="color:white;text-decoration:none" href="'+escape(link)+'">'+escape(action)+' &rarr;</a>':escape(action)+' &rarr;')+'</span>':''
 const html=`<table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="#edf4f3" style="background:radial-gradient(ellipse at top left,#c5e5e1,transparent 64%),radial-gradient(ellipse at bottom right,#d2ebe7,transparent 58%),#f8fbfa;font:15px Inter,Arial,sans-serif;color:#163e3c"><tr><td align="center" style="padding:24px 10px">
 <table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="#ffffff" style="max-width:580px;border:1px solid #d5e6e3;border-radius:14px;overflow:hidden">
 <tr><td bgcolor="#ffffff" style="padding:22px 6%;border-bottom:1px solid #dcece9;border-radius:13px 13px 0 0"><table role="presentation" cellspacing="0" cellpadding="0"><tr><td style="padding-right:14px"><img width="124" alt="AMPL Capital" style="display:block;width:124px;height:auto" src="cid:ampl-logo"></td><td style="vertical-align:middle"><span style="border-left:1px solid #b1ceca;padding:6px 0 6px 14px;color:#005d59;font:600 10px Arial;letter-spacing:1.4px">COMPLIANCE</span></td></tr></table></td></tr>
 <tr><td style="padding:30px 6%;text-align:left;line-height:1.55;overflow-wrap:anywhere">
 <span style="display:inline-block;padding:4px 12px;border-radius:20px;background:${tint};color:${color};font-size:12px;font-weight:bold">${escape(tag)}</span>
 <h1 style="font-size:23px;line-height:1.3;letter-spacing:-.5px;margin:16px 0 10px">${escape(heading)}</h1>
 <p style="margin:0 0 20px;color:#456260">${escape(body)}</p>
 ${code?'<div style="text-align:center;color:#006a62;font:bold 30px monospace;letter-spacing:6px;padding:20px;background:#eef8f6;border-radius:10px">'+escape(code)+'</div>':''}
 ${rows.length?'<table role="presentation" width="100%" cellpadding="10" cellspacing="0" style="background:#f3f8f7;font-size:14px;color:#284f4d;margin-bottom:22px;border-radius:8px">'+rows.map(([k,v])=>'<tr><td>'+escape(k)+'</td><td align="right" style="overflow-wrap:anywhere"><b>'+escape(v)+'</b></td></tr>').join('')+'</table>':''}
 ${button}<p style="border-top:1px solid #e0ece9;padding-top:16px;color:#58716e;font-size:12px;margin:24px 0 0">${escape(note)}</p></td></tr></table></td></tr></table>`
 return {title,subject,html,tint,color,attachments:[{'@odata.type':'#microsoft.graph.fileAttachment',name:'ampl.png',contentType:'image/png',contentId:'ampl-logo',isInline:true,contentBytes:logo}]}
}
const stages=[
 ['3 days left','green','Start preparing the filing today. Check the supporting documents and request anything missing.'],
 ['2 days left','yellow','Check what remains and flag any missing documents or approvals to the team today.'],
 ['Due tomorrow','yellow','Finish the final review and confirm that the filing is ready for submission tomorrow.'],
 ['Due today','red','Submit the filing today. Verify the receipt before marking the task Done in the dashboard.'],
 ['Overdue','black','Check whether the filing was submitted. If it is still outstanding, tell the administrator what is blocking it and when you expect to finish.']
]
function reminder(task,today,link){
 const due=Date.parse(task.due),days=(due-Date.parse(today))/86400000
 if(task.done||!Number.isInteger(days)||days>3)return null
 const [title,tone,body]=stages[Math.min(4,3-days)]
 const tag=days<0?-days+' day'+(days===-1?'':'s')+' overdue':title
 return message({title,subject:tag+' | '+task.name.replace(/[\r\n]/g,' '),tag,tone,heading:task.name,body,rows:[['Expected date',date(due-259200000)],['Due date',date(due)]],action:'Open dashboard',link,note:'Reminders stop when you mark this task Done.'})
}
function access(type,{name,email,code,link}){
 const options={
  test:['Delivery test','teal','AMPL Compliance delivery test','This is a test of the compliance mailbox. No account request or task was created.',null,'No action is required.'],
  request:['Access request','teal','Review employee access','A new employee has verified their email address. Review the details below, then approve or decline the request in the administrator dashboard.','Review request','Opening the dashboard does not grant access.'],
  otp:['Sign-in code','teal','Your sign-in code','Enter this code on the AMPL Compliance sign-in page within five minutes.',null,'Never share this code. If you did not request it, ignore this email.'],
  approved:['Access approved','green','Your access is approved','You can now manage compliance tasks. Sign in with your verified work email and a fresh one-time code.','Sign in','Use the same email address you registered with.'],
  declined:['Access declined','red','Your request was declined','Your administrator declined your request for employee access. If you believe this was a mistake, contact your administrator.',null,'You have not been granted dashboard access.']
 }
 const [title,tone,heading,body,action,note]=options[type]
 return message({title,subject:'AMPL Compliance | '+title,tag:title,tone,heading,body,rows:type==='request'?[['Name',name],['Work email',email]]:[],code:type==='otp'?code:null,link,action,note})
}
module.exports={reminder,access}
if(require.main===module){
 const items=['request','otp','approved','declined'].map(type=>access(type,{name:'Sample Employee',email:'employee@example.com',code:'482 915'}))
 items.push(...[3,2,1,0,-2].map(n=>reminder({name:'Shareholding Pattern (XBRL)',due:'2027-01-21'},'2027-01-'+(21-n))))
 const page=`<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>AMPL Compliance | Email previews</title>
 <link rel="stylesheet" href="assets/vendor/inter.css"><style>*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at top left,#d6eeeb,transparent 56%),#f7faf9;min-height:100vh;color:#103e3c;font:14px/1.5 Inter,'Segoe UI',Arial,sans-serif}header{background:white;border-bottom:1px solid #d9e7e5;padding:18px 5%;display:flex;align-items:center;justify-content:space-between;gap:12px}header b{font-size:19px}header span{color:#006d65;background:#e4f6f1;padding:5px 12px;border-radius:20px;font-size:12px}main{max-width:1060px;margin:32px auto;padding:0 20px;display:grid;grid-template-columns:220px minmax(0,1fr);gap:28px}h2{font-size:11px;text-transform:uppercase;letter-spacing:1.4px;color:#597572;margin:20px 8px 9px}button{border:none;background:none;color:#335854;font:inherit;text-align:left;cursor:pointer;padding:11px 14px;width:100%;border-radius:8px}button:hover{background:#edf3f2}button[aria-pressed=true]{background:#d9efeb;color:#005c54;font-weight:600}button i{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:10px}section{background:white;border:1px solid #d9e7e5;border-radius:15px;overflow:hidden;align-self:start;box-shadow:0 12px 38px #12413c0a}article{padding:20px 5%;overflow-wrap:anywhere}article b{font-size:18px}article div{color:#57726f;font-size:13px;margin-top:6px}footer{text-align:center;color:#54706d;font-size:12px;padding:12px}@media(max-width:720px){main{display:block;margin:10px auto;padding:0 8px}nav{display:flex;overflow:auto;margin-bottom:10px}button{white-space:nowrap;width:auto}h2{display:none}header b{font-size:15px}}</style>
 <header><div style="display:flex;align-items:center;gap:14px"><img src="assets/ampl-mail.png" alt="AMPL Capital" style="width:clamp(92px,15vw,140px)"><b style="border-left:1px solid #b1ceca;padding-left:14px">Email previews</b></div><span>Preview only</span></header><main><nav>${items.map((m,i)=>(i===0?'<h2>Account access</h2>':i===4?'<h2>Filing reminders</h2>':'')+'<button><i style="background:'+(m.color==='#fff'?'#151515':m.color)+'"></i>'+m.title+'</button>').join('')}</nav>
 ${items.map((m,i)=>'<section hidden><article><b>'+escape(m.subject)+'</b><div>From &nbsp; '+escape(config.sender)+'<br>To &nbsp; '+(i===0?'Administrator':i<4?'Employee':'Both employees')+'</div></article>'+m.html.replace('cid:ampl-logo','assets/ampl-mail.png')+'<footer>Sample data · Links and delivery disabled</footer></section>').join('')}</main>
 <script>const buttons=document.querySelectorAll('button');buttons.forEach((b,i)=>b.onclick=()=>{buttons.forEach(x=>x.setAttribute('aria-pressed',x===b));document.querySelectorAll('section').forEach((s,j)=>s.hidden=i!==j)});buttons[0].click()</script></html>`
 fs.writeFileSync(path.join(__dirname,'../public/email-preview.html'),page)
}
