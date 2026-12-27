"""Passwordless employee access. Challenges are local to this server process."""
import re,hmac, os, secrets, threading, time
import requests
import mailer
import accounts, health


lock=threading.Lock()
challenges={}
sent={}
pepper=secrets.token_bytes(32)

def send(address,code):
    mailer.deliver(address,dict(type='otp',code=code))

def signature(ticket,code):
    return hmac.digest(pepper,(ticket+code).encode(),'sha256')

def issue(address,label):
    address=address.strip().lower()
    label=' '.join(label.split())
    if not 1<=len(label)<=70 or not address or len(address)>254:
        return {'error':'Enter your name and work email.'},400
    if not mailer.enabled():
        return {'error':'Employee sign-in is awaiting mailbox setup. Contact your administrator.'},503
    if not re.fullmatch(r"[a-z0-9_+.-]{1,64}@amplcapital[.]com",address):
        return {'error':'Use your AMPL Capital work email.'},400
    key=address
    ticket=secrets.token_urlsafe(32)
    now=time.monotonic()
    with lock:
        for old in list(sent):
            if sent[old][-1]<now-3600:sent.pop(old);challenges.pop(old,None)
        if sum(len(v) for v in sent.values())>=24:return {'error':'Hourly send limit reached.'},429
        history=[t for t in sent.get(key,[]) if t>now-3600]
        if history and (now-history[-1]<60 or len(history)>=6):
            return {'error':'Please wait before requesting another code.'},429
        sent[key]=history+[now]
        challenges.pop(key,None)
    code=f'{secrets.randbelow(1000000):06d}'
    try:
        send(address,code)
        health.observe('Employee email')
    except Exception as exc:
        health.observe('Employee email',exc)
        return {'error':'Unable to deliver a code. Contact your administrator.'},503
    with lock:challenges[key]=[ticket,signature(ticket,code),now+300,5,label,address]
    return {'ticket':ticket}

def verify(ticket,code):
    with lock:
        for key,item in list(challenges.items()):
            if item[0]!=ticket:continue
            item[3]-=1
            if item[3]<=0 or item[2]<=time.monotonic():del challenges[key]
            if item[2]<=time.monotonic():return
            if len(code)==6 and hmac.compare_digest(item[1],signature(ticket,code)):
                challenges.pop(key,None)
                result=accounts.employee_session(key,item[4])
                mailer.wake.set()
                return result
            return
