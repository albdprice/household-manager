"""Opt-in phone access on a macOS Tailscale tunnel. No router or VPN changes."""
import ipaddress
import re
import secrets
import selectors
import subprocess
import time
import webbrowser
from http.cookies import SimpleCookie, CookieError
from http.server import HTTPServer
from urllib.parse import parse_qs

NETWORK=ipaddress.ip_network('100.64.0.0/10')

def tunnel(text):
    found=[]
    for part in re.split(r'(?m)(?=^\w+: flags=)',text):
        if not re.match(r'utun\d+: flags=.*<UP,',part) or 'inet6 fd7a:115c:a1e0:' not in part:continue
        match=re.search(r'\binet (100\.\d+\.\d+\.\d+) --> ',part)
        if match and ipaddress.ip_address(match[1]) in NETWORK:found.append(match[1])
    if len(found)!=1:raise ValueError('Connect Tailscale on this Mac, then restart Phone.command.')
    return found[0]

def address():
    return tunnel(subprocess.check_output(['/sbin/ifconfig'],text=True))

class Pairing:
    def __init__(self):
        self.code=f'{secrets.randbelow(10**12):012d}'
        self.session=secrets.token_urlsafe(32)
        self.until=time.monotonic()+600
        self.attempts=0
        self.device=None

    def allow(self,handler,post):
        peer=handler.client_address[0]
        if ipaddress.ip_address(peer) not in NETWORK:
            handler.send_error(403)
            return False
        cookies=SimpleCookie()
        try:cookies.load(handler.headers.get('Cookie',''))
        except CookieError:pass
        cookie=cookies.get('household_phone')
        if self.device==peer and cookie and secrets.compare_digest(cookie.value.encode(),self.session.encode()):
            return True
        if self.device or self.attempts>=6 or time.monotonic()>self.until:
            handler.respond('Pairing closed. Restart Phone.command on the Mac to pair again.',status=403)
        elif post and handler.path=='/pair':
            self.attempts+=1
            try:n=int(handler.headers.get('Content-Length','0'))
            except ValueError:n=0
            raw=handler.rfile.read(n) if 0<n<=128 else b''
            code=parse_qs(raw.decode('ascii',errors='replace')).get('code',[''])[0]
            if secrets.compare_digest(code.encode(),self.code.encode()):
                self.device=peer
                self.code=None
                handler.send_response(303)
                handler.send_header('Location','/')
                handler.send_header('Cache-Control','no-store')
                handler.send_header('Set-Cookie',f'household_phone={self.session}; HttpOnly; SameSite=Strict; Path=/')
                handler.end_headers()
            else:handler.respond('Incorrect pairing code. Return to the previous page to retry.',status=403)
        elif post:
            handler.send_error(403)
        else:
            handler.respond('''<!doctype html><meta name=viewport content="width=device-width,initial-scale=1">
            <style>body{margin:12%;background:#f7f6ef;color:#133d35;font:18px system-ui}input,button{display:block;padding:14px;font:inherit;margin:12px 0;max-width:100%;box-sizing:border-box}button{background:#15544b;color:white;border:0;border-radius:9px}</style>
            <h1>Household</h1><form method=post action="/pair"><label>Pair this phone with the code shown on your Mac<input type=password pattern="[0-9]{12}" inputmode=numeric autocomplete=off name=code required></label><button>Pair phone</button></form>''')
        return False

def run(app,db):
    ip=address()
    with HTTPServer(('127.0.0.1',0),app.Handler) as local, HTTPServer((ip,8765),app.Handler) as remote, selectors.DefaultSelector() as pool:
        remote.pairing=Pairing()
        for server in (local,remote):
            server.live_forecast=True
            server.db=db
            server.address='%s:%d'%server.server_address
            pool.register(server,selectors.EVENT_READ)
        print('Mac dashboard at http://'+local.address+'/')
        print('On your phone with Tailscale connected, open http://'+remote.address+'/')
        print('Enter this one-time code within 10 minutes:',remote.pairing.code)
        print('Keep this window open. Control-C ends both sessions.')
        webbrowser.open('http://'+local.address+'/')
        try:
            while True:
                for key,_ in pool.select():
                    key.fileobj.handle_request()
        except KeyboardInterrupt:pass
