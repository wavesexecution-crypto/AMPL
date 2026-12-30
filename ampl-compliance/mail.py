"""Sends sign-in codes from the compliance mailbox. Off unless both AMPL_MAIL settings exist.
Uses its own Microsoft app, never the OneDrive credential (AMPL_GRAPH)."""
import os,requests
TENANT='0effcd7b-2751-4896-80c1-08e63b03115d'
SENDER='compliance@amplcapital.com'

def ready():
    return bool(os.environ.get('AMPL_MAIL_CLIENT_ID') and os.environ.get('AMPL_MAIL_CLIENT_SECRET'))

def token():
    r=requests.post('https://login.microsoftonline.com/'+TENANT+'/oauth2/v2.0/token',data=dict(
        client_id=os.environ['AMPL_MAIL_CLIENT_ID'],client_secret=os.environ['AMPL_MAIL_CLIENT_SECRET'],
        grant_type='client_credentials',scope='https://graph.microsoft.com/.default'),timeout=12,allow_redirects=False)
    if r.status_code!=200:raise RuntimeError('mail sign-in failed')
    return r.json()['access_token']

def send_code(address,code,minutes):
    if not ready():raise RuntimeError('mail is off')
    html=f'''<div style="font:15px Arial,sans-serif;color:#103d3b;max-width:480px">
<h2 style="color:#00766d">AMPL Compliance</h2><p>Enter this code on the sign-in page within {minutes} minutes.</p>
<p style="text-align:center;font:bold 30px monospace;letter-spacing:6px;padding:20px;background:#eef8f6;border-radius:10px">{code}</p>
<p>Never share this code. If you did not request it, ignore this email.</p></div>'''
    r=requests.post('https://graph.microsoft.com/v1.0/users/'+SENDER+'/sendMail',headers={'Authorization':'Bearer '+token()},
        json={'message':{'subject':'AMPL Compliance | Sign-in code','body':{'contentType':'HTML','content':html},
        'toRecipients':[{'emailAddress':{'address':address}}]},'saveToSentItems':False},timeout=20,allow_redirects=False)
    if r.status_code!=202:raise RuntimeError('mail not accepted')
