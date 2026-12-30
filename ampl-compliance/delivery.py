"""Enable only with the sending app's private production settings and Mail.Send grant."""
import hashlib,hmac,secrets,re,os,requests
from database import connect
from flask import current_app
MAILBOX='compliance@amplcapital.com'

def notify(address,title,body):
    try:
        token=requests.post('https://login.microsoftonline.com/'+os.environ['MAIL_TENANT']+'/oauth2/v2.0/token',
            data=dict(client_id=os.environ['MAIL_CLIENT'],client_secret=os.environ['MAIL_SECRET'],
                scope='https://graph.microsoft.com/.default',grant_type='client_credentials'),timeout=8).json()['access_token']
        result=requests.post('https://graph.microsoft.com/v1.0/users/'+MAILBOX+'/sendMail',
            headers={'Authorization':'Bearer '+token},timeout=10,json={'message':{
            'subject':'AMPL Compliance | '+title,'body':{'contentType':'Text','content':body+'\n\nhttps://test2.seai.store/login'},
            'toRecipients':[{'emailAddress':{'address':address}}]}})
        if result.status_code==202:return True
    except Exception:pass
    current_app.logger.warning('Mail unavailable')
    return False

def signature(ticket,code):
    return hmac.new(os.environ['MAIL_SECRET'].encode(),(ticket+code).encode(),hashlib.sha256).hexdigest()

def issue(d):
    unavailable=({'error':'Employee sign-in is awaiting mailbox setup. Contact your administrator.'},503)
    if not all(os.getenv(k) for k in ['MAIL_TENANT','MAIL_CLIENT','MAIL_SECRET']):return unavailable
    email=str(d.get('email','')).lower().strip()
    label=str(d.get('label','')).strip()
    if not re.fullmatch(r'[a-z0-9_+.-]{1,64}@amplcapital[.]com',email) or not 1<=len(label)<=100:
        return {'error':'Enter your name and AMPL work email.'},400
    ticket=secrets.token_urlsafe(32)
    code=str(secrets.randbelow(1000000)).zfill(6)
    with connect() as db:
        db.execute('lock table ampl_compliance.hosted_otp in share row exclusive mode')
        db.execute('delete from ampl_compliance.hosted_otp where expires<=now()')
        if db.execute("select count(*) from ampl_compliance.hosted_otp").fetchone()[0]>=30 or db.execute(
            "select 1 from ampl_compliance.hosted_otp where email=%s and expires>now()+interval '9 minutes'",(email,)).fetchone():
            return {'error':'Please wait before requesting another code.'},429
        db.execute('delete from ampl_compliance.hosted_otp where email=%s',(email,))
        db.execute("insert into ampl_compliance.hosted_otp values(%s,%s,%s,%s,now()+interval '10 minutes',0)",(ticket,email,label,signature(ticket,code)))
    if not notify(email,'Sign-in code','Your code is '+code+'. It expires in 10 minutes. Do not share it.'):return unavailable
    return {'ticket':ticket}

def verify(d,start):
    ticket=str(d.get('ticket',''))
    with connect() as db:
        row=db.execute('update ampl_compliance.hosted_otp set attempts=attempts+1 where ticket=%s and expires>now() and attempts<5 returning email,label,digest',(ticket,)).fetchone()
        if not row or not hmac.compare_digest(row[2],signature(ticket,str(d.get('code','')))):
            return {'error':'Invalid or expired code.'},401
        db.execute('delete from ampl_compliance.hosted_otp where ticket=%s',(ticket,))
        email,label,_=row
        created=db.execute('insert into ampl_compliance.hosted_employees(id,email,label) values(%s,%s,%s) on conflict do nothing',(secrets.token_hex(16),email,label)).rowcount
        uid,name,approved=db.execute('select id,label,approved from ampl_compliance.hosted_employees where email=%s for update',(email,)).fetchone()
        if approved:return start(db,uid,name)
    if created:notify(MAILBOX,'Employee access request','Review the access request from '+email+' in the administrator dashboard.')
    return {'pending':True}
