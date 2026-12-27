"""One-time sign-in as compliance@amplcapital.com. Employees never sign in."""
from http.server import BaseHTTPRequestHandler,HTTPServer
from urllib.parse import parse_qs,urlencode,urlsplit
import base64,hashlib,secrets,time,webbrowser
import graph_client as client
from graph_client import Problem,requests
ACCOUNT='compliance@amplcapital.com'
def sign_in(wait=300):
    verifier=secrets.token_urlsafe(64)
    challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    state=secrets.token_urlsafe(24)
    answer={}
    class Reply(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            query={k:v[0] for k,v in parse_qs(urlsplit(self.path).query).items()}
            if 'state' not in query:return self.send_error(404)
            answer.update(query)
            self.send_response(200)
            self.send_header('Content-Type','text/plain; charset=utf-8')
            self.end_headers()
            self.wfile.write(b'You can close this tab and return to the sign-in window.')
    with HTTPServer(('127.0.0.1',0),Reply) as server:
        server.timeout=1
        back='http://localhost:%d'%server.server_port
        webbrowser.open(client.LOGIN+'/authorize?'+urlencode(dict(client_id=client.CLIENT,response_type='code',redirect_uri=back,
            scope=client.USER_SCOPE,state=state,code_challenge=challenge,code_challenge_method='S256',login_hint=ACCOUNT,prompt='select_account')))
        end=time.time()+wait
        while not answer and time.time()<end:server.handle_request()
    if not answer:raise Problem('Sign-in timed out. Run SignIn.cmd again.')
    if not secrets.compare_digest(answer['state'],state):raise Problem('Unexpected sign-in reply. Nothing saved.')
    if 'code' not in answer:raise Problem('Microsoft did not complete sign-in: '+answer.get('error_description',answer.get('error','unknown'))[:300])
    r=requests.post(client.LOGIN+'/token',data=dict(client_id=client.CLIENT,grant_type='authorization_code',code=answer['code'],
        redirect_uri=back,code_verifier=verifier,scope=client.USER_SCOPE),timeout=15,allow_redirects=False)
    data=r.json()
    if r.status_code!=200 or 'refresh_token' not in data:raise Problem('Microsoft refused sign-in: '+data.get('error_description','')[:300])
    mine=requests.get('https://graph.microsoft.com/v1.0/me/drive?$select=id',headers={'Authorization':'Bearer '+data['access_token']},timeout=25,allow_redirects=False)
    if mine.status_code!=200 or mine.json().get('id')!=client.DRIVE:raise Problem('Sign in as '+ACCOUNT+'. Nothing saved.')
    client.save(client.USER,data['refresh_token'])
def main():
    print('Your browser will open. Sign in as',ACCOUNT)
    try:
        sign_in()
        print('Signed in. Saved encrypted for your Windows account.')
        from library import scope,status
        print(status(scope())['message'])
    except Problem as exc:print(exc)
    except requests.RequestException:print('Microsoft is unavailable. Check the internet connection and try again.')
if __name__=='__main__':main()
