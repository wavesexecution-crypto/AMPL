const {reminder, access}=require('./templates.cjs')
const input=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
const rendered=input.type==='reminder'?reminder(input.task,input.today,input.link):access(input.type,input)
process.stdout.write(JSON.stringify(rendered))
