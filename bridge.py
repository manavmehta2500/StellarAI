"""Loopback HTTP bridge for Roblox Studio & other local tools; uses the in-process custom model.
Supports multiple simultaneous clients (Studio + Blender etc.) via threaded server and a
command queue so MCP can drive Studio: Studio polls /studio/poll, MCP enqueues via /studio/enqueue.
Auto-connect: Studio plugin polls health on startup, no manual button needed.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json, os, sys, threading, time, uuid, collections

def _root(): return Path(sys.executable).resolve().parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parent

def start_bridge(engine):
    root=_root()
    def token():
        try: cfg=json.loads((root/'settings.json').read_text(encoding='utf-8'))
        except Exception: cfg={}
        return os.getenv('ROBLOX_MCP_TOKEN',cfg.get('bridge_token',''))

    # Multi-client command queue for Studio control
    pending = collections.deque(maxlen=100)  # each item: {id, command, args, ts}
    results = {}  # id -> {ok, result, ts}
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def send_json(self,status,obj, extra_headers=None):
            body=json.dumps(obj,ensure_ascii=False).encode('utf-8')
            self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Content-Length',str(len(body)))
            self.send_header('Access-Control-Allow-Origin','*')
            self.send_header('Access-Control-Allow-Headers','Content-Type, X-Bridge-Token, X-Token')
            self.send_header('Access-Control-Allow-Methods','GET, POST, OPTIONS, DELETE')
            if extra_headers:
                for k,v in extra_headers.items():
                    self.send_header(k,v)
            self.end_headers(); self.wfile.write(body)
        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header('Access-Control-Allow-Origin','*')
            self.send_header('Access-Control-Allow-Headers','Content-Type, X-Bridge-Token, X-Token')
            self.send_header('Access-Control-Allow-Methods','GET, POST, OPTIONS, DELETE')
            self.send_header('Content-Length','0')
            self.end_headers()
        def do_GET(self):
            from urllib.parse import urlparse, parse_qs
            parsed=urlparse(self.path)
            path=parsed.path
            qs=parse_qs(parsed.query)
            if path=='/health':
                self.send_json(200,{'ok':True,'model_trained':engine.model is not None, 'pending':len(pending), 'time':int(time.time())})
                return
            if path=='/studio/poll':
                # Studio polls for next command — requires valid token
                shared=token()
                tok=self.headers.get('X-Bridge-Token') or self.headers.get('X-Token') or qs.get('token',[''])[0]
                if shared and not shared.startswith('CHANGE-ME') and tok!=shared:
                    self.send_json(401,{'error':'Invalid bridge token'});return
                with lock:
                    if pending:
                        cmd=pending.popleft()
                        self.send_json(200,{'ok':True,'command':cmd})
                    else:
                        self.send_json(200,{'ok':True,'command':None})
                return
            if path=='/studio/pending':
                # debug view
                with lock:
                    self.send_json(200,{'ok':True,'pending':list(pending)})
                return
            if path.startswith('/studio/result/'):
                # GET result of a command by id
                cid=path.split('/')[-1]
                with lock:
                    r=results.get(cid)
                if r:
                    self.send_json(200,{'ok':True,'result':r})
                else:
                    self.send_json(404,{'error':'No result yet'})
                return
            self.send_json(404,{'error':'Not found'})
        def do_POST(self):
            from urllib.parse import urlparse
            parsed=urlparse(self.path)
            path=parsed.path
            # enqueue from MCP -> Studio
            if path in ('/studio/enqueue','/studio/command'):
                shared=token()
                tok=self.headers.get('X-Bridge-Token') or self.headers.get('X-Token')
                if shared and not shared.startswith('CHANGE-ME') and tok!=shared:
                    self.send_json(401,{'error':'Set matching private tokens in settings.json and RobloxStudioPlugin.lua.'});return
                try:
                    size=int(self.headers.get('Content-Length','0'))
                    if size<1 or size>200000: self.send_json(413,{'error':'Request too large or empty.'});return
                    obj=json.loads(self.rfile.read(size).decode('utf-8'))
                    command=str(obj.get('command') or obj.get('action') or obj.get('question') or 'unknown').strip()
                    args=obj.get('args') or obj.get('params') or {k:v for k,v in obj.items() if k not in ('command','action','question')}
                    cid=str(uuid.uuid4())
                    item={'id':cid,'command':command,'args':args,'ts':int(time.time())}
                    with lock:
                        pending.append(item)
                    self.send_json(200,{'ok':True,'id':cid,'queued':command})
                except Exception as exc:
                    self.send_json(500,{'error':str(exc)})
                return
            if path=='/studio/result':
                # Studio posts back execution result
                shared=token()
                tok=self.headers.get('X-Bridge-Token') or self.headers.get('X-Token')
                if shared and not shared.startswith('CHANGE-ME') and tok!=shared:
                    self.send_json(401,{'error':'Invalid token'});return
                try:
                    size=int(self.headers.get('Content-Length','0'))
                    obj=json.loads(self.rfile.read(size).decode('utf-8')) if size>0 else {}
                    cid=str(obj.get('id') or obj.get('commandId') or '')
                    with lock:
                        if cid:
                            results[cid]={'ok':bool(obj.get('ok', True)),'result':obj.get('result'),'error':obj.get('error'),'ts':int(time.time())}
                            # keep only last 50 results
                            if len(results)>50:
                                oldest=sorted(results.items(), key=lambda x: x[1].get('ts',0))[0][0]
                                del results[oldest]
                    self.send_json(200,{'ok':True})
                except Exception as exc:
                    self.send_json(500,{'error':str(exc)})
                return
            if path!='/ask':
                self.send_json(404,{'error':'Not found'});return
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
    print(f'Stellar Studio bridge listening on 127.0.0.1:{port} (multi-client queue ready)',file=sys.stderr)
    return server
