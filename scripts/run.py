"""Owns only its child processes; stop is an authenticated loopback request."""
import argparse
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path.insert(0,str(ROOT))

def main():
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env')
    parser=argparse.ArgumentParser();parser.add_argument('--admin',action='store_true');parser.add_argument('--no-browser',action='store_true');args=parser.parse_args()
    state=ROOT/'data/service.json';state.parent.mkdir(exist_ok=True)
    if state.exists():
        try:
            old=json.loads(state.read_text()); req=urllib.request.Request('http://127.0.0.1:'+str(old['control'])+'/status',headers={'Authorization':old['token']})
            with urllib.request.urlopen(req,timeout=2) as r:
                if r.status==200: webbrowser.open(old['url']+('/admin' if args.admin else '/'));return
        except Exception: pass
    host=os.getenv('HOST','127.0.0.1');port=int(os.getenv('PORT','8000'));url=os.getenv('SITE_URL','http://127.0.0.1:'+str(port)).rstrip('/')
    control_token=secrets.token_urlsafe(32);stop=threading.Event()
    class Control(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def do_GET(self):
            if not secrets.compare_digest(self.headers.get('Authorization',''),control_token): self.send_error(403);return
            self.send_response(200);self.end_headers();self.wfile.write(b'OK')
            if self.path=='/stop': stop.set()
    server=HTTPServer(('127.0.0.1',0),Control)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    (ROOT/'logs').mkdir(exist_ok=True);children=[];files=[]
    try:
        for name,command in [('web',[sys.executable,'-m','uvicorn','backend.main:app','--host',host,'--port',str(port),'--no-access-log']),('bot',[sys.executable,'-m','backend.bot'])]:
            if name=='bot' and not os.getenv('TELEGRAM_BOT_TOKEN'): continue
            log=open(ROOT/'logs'/f'{name}.log','a',encoding='utf-8');files.append(log)
            children.append((name,subprocess.Popen(command,cwd=ROOT,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)))
        state.write_text(json.dumps(dict(control=server.server_port,token=control_token,url=url)),encoding='utf-8')
        ready=False
        for _ in range(60):
            if children[0][1].poll() is not None: raise RuntimeError('Website exited; see logs/web.log')
            try:
                with urllib.request.urlopen(url+'/api/health',timeout=1) as r:
                    if r.status==200: ready=True;break
            except Exception: time.sleep(.5)
        if not ready: raise RuntimeError('Website did not start within 30 seconds; see logs/web.log')
        if not args.no_browser:webbrowser.open(url+('/admin' if args.admin else '/'))
        while not stop.wait(2):
            if children[0][1].poll() is not None: raise RuntimeError('Website stopped unexpectedly; see logs/web.log')
            if len(children)>1 and children[1][1].poll() is not None:
                print('Bot stopped. Website is still available. See logs/bot.log.');children=children[:1]
    except KeyboardInterrupt: pass
    finally:
        for name,p in children:
            if p.poll() is None:
                p.terminate()
                try:p.wait(timeout=10)
                except subprocess.TimeoutExpired:p.kill();p.wait()
        server.shutdown()
        for f in files:f.close()
        state.unlink(missing_ok=True)

if __name__=='__main__': main()
