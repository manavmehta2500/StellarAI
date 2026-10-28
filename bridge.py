"""Loopback HTTP bridge for Roblox Studio; uses the in-process custom model."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json, os, sys, threading

def _root(): return Path(sys.executable).resolve().parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parent

def start_bridge(engine):
    root=_root()
    def token():
        try: cfg=json.loads((root/'settings.json').read_text(encoding='utf-8'))
        except Exception: cfg={}
        return os.getenv('ROBLOX_MCP_TOKEN',cfg.get('bridge_token',''))
    class Handler(BaseHTTPRequestHandler):
        def send_json(self,status,obj):
            body=json.dumps(obj,ensure_ascii=False).encode('utf-8')
            self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Content-Length',str(len(body))); self.send_header('Access-Control-Allow-Headers','Content-Type, X-Bridge-Token')
            self.send_header('Access-Control-Allow-Methods','GET, POST, OPTIONS'); self.end_headers(); self.wfile.write(body)
        def do_OPTIONS(self): self.send_json(200,{'ok':True})
        def do_GET(self):
            if self.path=='/health':self.send_json(200,{'ok':True,'model_trained':engine.model is not None})
            else:self.send_json(404,{'error':'Not found'})
        def do_POST(self):
            if self.path!='/ask':self.send_json(404,{'error':'Not found'});return
            shared=token()
            if not shared or shared.startswith('CHANGE-ME') or self.headers.get('X-Bridge-Token','')!=shared:
                self.send_json(401,{'error':'Set matching private tokens in settings.json and RobloxStudioPlugin.lua.'});return
            try:
                size=int(self.headers.get('Content-Length','0'))
                if size<1 or size>40000:self.send_json(413,{'error':'Request too large or empty.'});return
                obj=json.loads(self.rfile.read(size).decode('utf-8'))
                question=str(obj.get('question','')).strip()
                if not question:self.send_json(400,{'error':'Question is required.'});return
                self.send_json(200,{'answer':engine.ask(question,str(obj.get('context',''))[:12000])})
            except Exception as exc:self.send_json(500,{'error':str(exc)})
        def log_message(self,fmt,*args):print('[Stellar Studio bridge] '+fmt%args,file=sys.stderr)
    port=int(os.getenv('STELLAR_BRIDGE_PORT','8765') or 8765)
    try: server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    except OSError as exc:
        print(f'[Stellar Studio bridge] Port {port} already in use; another app instance may be hosting it: {exc}',file=sys.stderr)
        return None
    threading.Thread(target=server.serve_forever,name='roblox-studio-bridge',daemon=True).start()
    print(f'Stellar Studio bridge listening on 127.0.0.1:{port}',file=sys.stderr)
    return server
