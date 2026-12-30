"""Employee sign-in with emailed one-time codes. Codes and tickets are stored only as hashes."""
import hashlib,json,re,secrets,time
from database import connect
import mail

WORK=re.compile(r'[a-z0-9_+.-]{1,64}@amplcapital[.]com')
MINUTES,GUESSES=5,5
GAP,PER_ADDRESS,PER_NETWORK,TOTAL=60,6,10,30   # seconds between codes, then codes per hour
OFF={'error':'Employee sign-in is not available online yet. Use the office dashboard.'},503
WRONG={'error':'Invalid or expired code. Request a new one.'},401

def digest(*parts):
    return hashlib.sha256('\0'.join(parts).encode()).hexdigest()

def within_limits(db,address,network):
    """Counts this request. One locked row holds the last hour, so all server copies share it."""
    db.execute('select pg_advisory_xact_lock(61418103)')
    row=db.execute("select value from ampl_compliance.hosted_keys where name='otp-rate'").fetchone()
    now=time.time()
    seen={k:kept for k,v in (json.loads(row[0]) if row else {}).items() if (kept:=[t for t in v if t>now-3600])}
    mine,theirs='a'+digest(address)[:24],'n'+digest(network)[:24]
    if (seen.get(mine,[0])[-1]>now-GAP or len(seen.get(mine,[]))>=PER_ADDRESS
        or len(seen.get(theirs,[]))>=PER_NETWORK or len(seen.get('all',[]))>=TOTAL):return False
    for key in (mine,theirs,'all'):seen.setdefault(key,[]).append(int(now))
    db.execute("insert into ampl_compliance.hosted_keys(name,value) values('otp-rate',%s) on conflict(name) do update set value=excluded.value",(json.dumps(seen),))
    return True

def issue(data,network):
    """Every company address gets the same answer, whether or not it exists or has access."""
    if not mail.ready():return OFF
    address,label=data.get('email'),data.get('label')
    if not isinstance(address,str) or not isinstance(label,str):return {'error':'Enter your name and work email.'},400
    address,label=address.strip().lower(),' '.join(label.split())
    if not 1<=len(label)<=70:return {'error':'Enter your name and work email.'},400
    if not WORK.fullmatch(address):return {'error':'Use your AMPL Capital work email.'},400
    ticket,code=secrets.token_urlsafe(32),f'{secrets.randbelow(1000000):06d}'
    with connect() as db:
        if not within_limits(db,address,network):return {'error':'Please wait before requesting another code.'},429
        db.execute('delete from ampl_compliance.hosted_otp where expires<=now()')
        db.execute("""insert into ampl_compliance.hosted_otp(ticket,email,label,digest,expires,attempts)
            values(%s,%s,%s,%s,now()+interval '5 minutes',0)
            on conflict(email) do update set ticket=excluded.ticket,label=excluded.label,
            digest=excluded.digest,expires=excluded.expires,attempts=0""",(digest(ticket),address,label,digest(ticket,code)))
    try:mail.send_code(address,code,MINUTES)
    except Exception as exc:
        # Type only: the message could contain the address.
        print('Sign-in code not sent:',type(exc).__name__,flush=True)
        with connect() as db:db.execute('delete from ampl_compliance.hosted_otp where ticket=%s',(digest(ticket),))
        return {'error':'Unable to send codes right now. Contact your administrator.'},503
    return {'ticket':ticket}

def verify(data,start):
    ticket,code=data.get('ticket'),data.get('code')
    if not isinstance(ticket,str) or not isinstance(code,str) or not re.fullmatch('[0-9]{6}',code):return WRONG
    with connect() as db:
        # Counting the guess first locks the row, so parallel guesses cannot exceed the limit.
        row=db.execute('''update ampl_compliance.hosted_otp set attempts=attempts+1
            where ticket=%s and expires>now() and attempts<%s returning email,label,digest''',(digest(ticket),GUESSES)).fetchone()
        if not row or not secrets.compare_digest(row[2],digest(ticket,code)):return WRONG
        db.execute('delete from ampl_compliance.hosted_otp where ticket=%s',(digest(ticket),))
        db.execute('insert into ampl_compliance.hosted_employees(id,email,label) values(%s,%s,%s) on conflict(email) do nothing',(secrets.token_hex(12),row[0],row[1]))
        uid,label,approved=db.execute('select id,label,approved from ampl_compliance.hosted_employees where email=%s for update',(row[0],)).fetchone()
        return start(db,uid,label) if approved else {'pending':True}
