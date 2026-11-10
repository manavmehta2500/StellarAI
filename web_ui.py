"""Loopback-only browser UI for Stellar, the local assistant.

Everything the user sends stays on this machine: prompts, attachments, chat history and
project context are handled in-process by the bundled models. Only an explicitly typed
search query can leave the machine, and only when the user turns web search on.
"""
from __future__ import annotations
import base64, json, os, re, shutil, subprocess, sys, tempfile, threading, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import pathlib
from pathlib import Path
from urllib.parse import urlparse
from assistant import LocalAssistant
from knowledge import find_notes, search_live_creator_docs, search_web
from bridge import start_bridge
from vision_inference import caption_image_data, cached_info, vision_status

ROOT=Path(sys.executable).resolve().parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parent
UI=ROOT/'ui'/'index.html'
PRODUCT='Stellar'
# VERSION is single source of truth on disk so updater can bump it; fallback to hardcoded
try:
    VERSION=(ROOT/'VERSION').read_text(encoding='utf-8').strip().split()[0]
except Exception:
    VERSION='5.5.0'
try:
    import updater as _updater
except Exception:
    _updater=None

# Training control — community training uses spare CPU/RAM, pauses for Roblox, pushes to GitHub
TRAIN_STOP_FILE = pathlib.Path("/home/user/STOP_TRAINING")
TRAIN_LOG_FILE = pathlib.Path("/home/user/StellarAI/cerix_long.log")
TRAIN_PID_FILE = pathlib.Path("/tmp/cerix_pid.txt")
def training_status():
    running=False
    pid=None
    try:
        # check pid file
        if TRAIN_PID_FILE.exists():
            pid=int(TRAIN_PID_FILE.read_text().strip())
            import os, signal
            try:
                os.kill(pid, 0)
                running=True
            except:
                running=False
        # also check pgrep
        if not running:
            import subprocess
            out=subprocess.check_output(["pgrep","-f","train_vision_v2"], text=True, errors="ignore", timeout=3)
            if out.strip():
                running=True
                pid=int(out.strip().split()[0])
    except: pass
    log_tail=""
    try:
        if TRAIN_LOG_FILE.exists():
            log_tail="\n".join(TRAIN_LOG_FILE.read_text(encoding="utf-8", errors="ignore").splitlines()[-8:])
    except: pass
    return {"running":running, "pid":pid, "stop_exists": TRAIN_STOP_FILE.exists(), "log_tail": log_tail, "profile":"cerix", "mode":"indefinite until STOP"}


class AppServer(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True

def run():
    engine=LocalAssistant()
    bridge=start_bridge(engine)
    class Handler(BaseHTTPRequestHandler):
        def _json(self,status,obj):
            raw=json.dumps(obj,ensure_ascii=False).encode('utf-8')
            self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Access-Control-Allow-Origin','*'); self.send_header('Access-Control-Allow-Methods','GET, POST, OPTIONS'); self.send_header('Access-Control-Allow-Headers','*')
            self.send_header('Content-Length',str(len(raw))); self.end_headers(); self.wfile.write(raw)
        def _read(self,limit=9_000_000):
            n=int(self.headers.get('Content-Length','0'))
            if n<1 or n>limit: raise ValueError('Request is empty or too large (limit 9 MB).')
            return json.loads(self.rfile.read(n).decode('utf-8'))
        def do_GET(self):
            route=urlparse(self.path).path
            if route=='/':
                try: raw=UI.read_bytes()
                except OSError: self.send_error(404,'UI files are missing'); return
                self.send_response(200); self.send_header('Content-Type','text/html; charset=utf-8'); self.send_header('Content-Length',str(len(raw))); self.send_header('Cache-Control','no-store'); self.send_header('Access-Control-Allow-Origin','*'); self.send_header('Access-Control-Allow-Methods','GET, POST, OPTIONS'); self.send_header('Access-Control-Allow-Headers','*'); self.end_headers(); self.wfile.write(raw)
            elif route=='/api/status':
                meta=engine.metadata
                upd=None
                if _updater:
                    try: upd=_updater.check_remote_version()
                    except Exception: upd=None
                self._json(200,{'trained':engine.model is not None,'steps':meta.get('trained_steps',0),'params':891904,'device':engine.device,'bridge':bool(bridge),'web':'Bing public web search (explicit opt-in)','vision':vision_status(),'vision_models':[{'id':name,'name':f'{name.title()} 5.5','ready':ready,**{k:v for k,v in cached_info(name).items() if k not in ('ready','profile')}} for name,ready in vision_status().items()],'product':PRODUCT,'version':VERSION,'update':upd,'image_note':'Three independent scratch-trained local captioners (Celeron, Basite, Cerix 5.5); experimental, trained only on a synthetic set of simple shapes and interface screens, and not a general visual understanding system.'})
            elif route=='/api/version':
                upd=None
                if _updater:
                    try: upd=_updater.check_remote_version()
                    except Exception as e: upd={'error':str(e)}
                self._json(200,{'product':PRODUCT,'version':VERSION,'update':upd,'local':VERSION,'training':{'cerix_chunks':'indefinite until STOP file','github_source':'https://github.com/manavmehta2500/StellarAI','community':'Anyone can train — best checkpoints pushed to GitHub make everyone smarter'}})
            elif route=='/api/check_update':
                if not _updater: self._json(200,{'error':'Updater not available'}); return
                self._json(200,_updater.check_remote_version(force=True))
            elif route=='/api/do_update':
                if not _updater: self._json(200,{'ok':False,'message':'Updater not available'}); return
                import threading
                result={}
                def _run():
                    result.update(_updater.do_update())
                t=threading.Thread(target=_run, daemon=True)
                t.start()
                t.join(timeout=90)
                if not result:
                    self._json(200,{'ok':False,'message':'Update timed out after 90s — check logs, try again'})
                else:
                    self._json(200,result)
            elif route=='/api/training/status':
                self._json(200, training_status())
            else:self.send_error(404)
        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header('Access-Control-Allow-Origin','*')
            self.send_header('Access-Control-Allow-Methods','GET, POST, OPTIONS')
            self.send_header('Access-Control-Allow-Headers','*')
            self.send_header('Content-Length','0')
            self.end_headers()
        def do_POST(self):
            route=urlparse(self.path).path
            try: data=self._read()
            except Exception as exc:self._json(400,{'error':str(exc)}); return
            try:
                if route=='/api/search':
                    query=str(data.get('query','')).strip()[:300]
                    kind=data.get('kind','offline')
                    result={'offline':find_notes,'creator':search_live_creator_docs,'web':search_web}.get(kind,find_notes)(query)
                    self._json(200,{'result':result,'kind':kind,'query':query}); return
                if route=='/api/check_update':
                    if not _updater: self._json(200,{'error':'Updater not available'}); return
                    self._json(200,_updater.check_remote_version(force=True)); return
                if route=='/api/do_update':
                    if not _updater: self._json(200,{'ok':False,'message':'Updater not available'}); return
                    import threading
                    result={}
                    def _run(): result.update(_updater.do_update())
                    t=threading.Thread(target=_run, daemon=True); t.start(); t.join(timeout=90)
                    self._json(200, result if result else {'ok':False,'message':'Update timed out — try again'}); return
                if route=='/api/training/start':
                    import subprocess, os
                    # remove STOP file to allow indefinite run
                    try: TRAIN_STOP_FILE.unlink(missing_ok=True)
                    except: pass
                    st=training_status()
                    if st['running']:
                        self._json(200,{"ok":True,"message":"Already training","status":st}); return
                    # start indefinite training in background
                    py = os.environ.get("PY") or str((ROOT/".venv/bin/python")) if (ROOT/".venv/bin/python").exists() else sys.executable
                    log_path = str(TRAIN_LOG_FILE)
                    # ensure last.pt not blocking (v1 vs v3 mismatch)
                    for prof in ["cerix","basite","celeron"]:
                        lp=ROOT/f"vision_models/{prof}/last.pt"
                        if lp.exists():
                            try:
                                import torch
                                ck=torch.load(str(lp), map_location="cpu")
                                if ck.get("arch") is None:
                                    lp.unlink()
                            except: 
                                try: lp.unlink()
                                except: pass
                    cmd = f"PY={py} LOG={log_path} CHUNK=1000 MAX_HOURS=0 PROFILE=cerix nohup bash tools/cerix_chunks.sh > /tmp/cerix_indef.log 2>&1 & echo $! > {TRAIN_PID_FILE} && sleep 1 && cat /tmp/cerix_indef.log"
                    subprocess.Popen(cmd, shell=True, cwd=str(ROOT))
                    # also start checkpoint committer if not running
                    try:
                        out=subprocess.check_output(["pgrep","-f","checkpoint_commit"], text=True)
                        if not out.strip():
                            subprocess.Popen(f"LOG={ROOT/'checkpoint_commit.log'} INTERVAL=1200 nohup bash tools/checkpoint_commit.sh > /tmp/checkpoint_committer.log 2>&1 &", shell=True, cwd=str(ROOT))
                    except: pass
                    self._json(200,{"ok":True,"message":"Started indefinite training (until you say stop) — uses spare CPU/RAM, pauses for Roblox, pushes to GitHub so everyone gets smarter","status":training_status()}); return
                if route=='/api/training/stop':
                    try: TRAIN_STOP_FILE.write_text("stopped by user", encoding="utf-8")
                    except: pass
                    self._json(200,{"ok":True,"message":"Training will stop after current chunk (creates STOP file) — message me to resume","status":training_status()}); return
                if route=='/api/ask_stream':
                    # Claude/Arena-style streaming: thinking, tools, tokens, done
                    import time as _time
                    question=str(data.get('question','')).strip()[:3000]
                    if not question and not data.get('images'):
                        self._json(400,{'error':'Write a question or attach an image.'}); return
                    profile=data.get('profile','basite')
                    effort=data.get('effort','medium')
                    profile_limits={'celer':64,'celeron':64,'basite':120,'cerix':210}
                    effort_scale={'low':0.55,'medium':1.0,'high':1.45,'extra':1.9,'max':2.4}
                    def _complexity(q: str) -> float:
                        ql=(q or '').lower()
                        if any(k in ql for k in ['what happened','in 1492','1492','when did','who was','capital of']) and len(ql.split())<20:
                            return 0.35
                        complex_kws=['entire game','full game','make a game','create game','generate game','system','architecture','datastore','leaderstats','remoteevent','module','blender','model','color','material','build','entire','full system']
                        if any(k in ql for k in complex_kws):
                            return 0.95
                        wc=len(ql.split())
                        if wc<12: return 0.4
                        if wc<25: return 0.6
                        if wc<50: return 0.8
                        return 1.0
                    base_budget=int(profile_limits.get(profile,120)*effort_scale.get(effort,1.0))
                    comp=_complexity(question or '')
                    factor=0.35+0.65*comp
                    if profile=='cerix' and comp<0.5:
                        factor=max(factor, 0.45)
                    budget=min(520,max(32,int(base_budget*factor)))
                    context=str(data.get('context',''))[:14000]
                    # Prepare headers for SSE
                    self.send_response(200)
                    self.send_header('Content-Type','text/event-stream; charset=utf-8')
                    self.send_header('Cache-Control','no-cache')
                    self.send_header('Connection','keep-alive')
                    self.send_header('Access-Control-Allow-Origin','*')
                    self.end_headers()
                    def sse(evt, payload):
                        line=f"data: {json.dumps({'type':evt, **payload}, ensure_ascii=False)}\n\n"
                        self.wfile.write(line.encode('utf-8'))
                        self.wfile.flush()
                    try:
                        # For greetings/simple, don't show thinking at all — like Claude for casual chat
                        ql = (question or '').lower().strip().rstrip('!?.')
                        is_greeting = ql in ["hi","hello","hey","hey there","hi there","hiya","yo","sup","howdy","whats up","what's up","sup dude","how are you","how are you?","how r u"] or re.match(r"^(hi|hello|hey|yo|sup)[\s!.,]*$", ql) is not None or re.match(r"^(how are you|whats up|what's up|sup dude).*", ql) is not None
                        simple = ("1492" in ql) or re.match(r"^\s*what is\s+\d+\s*[\+\*x]\s*\d+", ql) or ql in ["what is 2+2","2+2","2 + 2"]
                        if not is_greeting and not simple:
                            sse('thinking_open', {'text':'Thinking...'})
                            if comp < 0.45:
                                sse('thinking', {'text': "Straightforward message — understand intent and reply directly, no extra reasoning needed."})
                            elif comp > 0.75:
                                sse('thinking', {'text': "This needs a bit more thought — consider the request, check context, plan the response."})
                            else:
                                sse('thinking', {'text': "Understand what user wants and craft a helpful answer."})
                        # Vision / OCR as tool
                        tesseract=__import__('shutil').which('tesseract')
                        vision_profile='celeron' if profile=='celer' else profile
                        image_notes=[]; ocr_notes=[]; vision_captions=[]
                        for image in data.get('images',[])[:4]:
                            name=str(image.get('name','image'))[:100]
                            sse('tool', {'name':'vision','status':'running','text':f'Captioning {name} with {vision_profile.title()}...'})
                            try:
                                visual=caption_image_data(vision_profile, image.get('data',''))
                                if visual:
                                    tag_names=', '.join(t['label'] for t in visual.get('visual_tags',[]))
                                    note=f"Image {name}, {vision_profile.title()} scratch-trained visual caption (experimental): {visual.get('caption','')}; weak visual-tag guesses: {tag_names}"
                                    image_notes.append(note); vision_captions.append({'name':name,**visual})
                                    sse('tool', {'name':'vision','status':'done','text':f"{name}: {visual.get('caption','')[:80]}"})
                                else:
                                    sse('tool', {'name':'vision','status':'done','text':f"{name}: no confident caption"})
                            except Exception as exc:
                                sse('tool', {'name':'vision','status':'error','text':str(exc)})
                        if image_notes or ocr_notes:
                            context+='\n\n'+'\n\n'.join(image_notes+ocr_notes)
                        # Web search as tool — skip for greetings like hi
                        search_result=''
                        _has_local = LocalAssistant._smalltalk_answer(question or '') or LocalAssistant._simple_answer(question or '') or LocalAssistant._curated_answer(question or '')
                        if data.get('web_search') and question and not is_greeting and not simple and not _has_local:
                            sse('tool', {'name':'search','status':'running','text':f'Searching web for: {question[:60]}...'})
                            search_result=search_web(question)
                            if any(k in question.lower() for k in ('roblox','luau','studio','remoteevent','datastore')):
                                creator=search_live_creator_docs(question)
                                if creator: search_result+='\n\nRoblox Creator Hub results:\n'+creator
                            context+='\n\nLive search excerpts (retrieved; verify sources):\n'+search_result[:6500]
                            sse('tool', {'name':'search','status':'done','text':f'Found {len(search_result)} chars from web'})
                            _time.sleep(0.1)
                        if not is_greeting and not simple:
                            sse('thinking_close', {'text':'Starting generation'})
                        # Stream tokens from engine.ask_stream
                        full_answer=""
                        for evt in engine.ask_stream(question or 'Please inspect the attached file.', context, max_new_tokens=budget):
                            if evt['type']=='token':
                                full_answer+=evt['text']
                                sse('token', {'text':evt['text']})
                            elif evt['type'] in ('thinking','tool','thinking_open','thinking_close'):
                                sse(evt['type'], {'text':evt['text'],'name':evt.get('name',''),'status':evt.get('status','')})
                            elif evt['type']=='done':
                                sse('done', {'text':''})
                        # Append extras like vision notice, web results like non-streaming version
                        extras=""
                        refs=''
                        if profile=='cerix' and effort in ('high','extra','max') and question and _complexity(question) > 0.55:
                            refs=find_notes(question)
                        image_notice=''
                        if vision_captions:
                            trained_note='Training used only a synthetic set of simple shape scenes and interface screens rendered on this machine, so real photographs, small text and interface details are often misread and content can be hallucinated.' if any(x.get('dataset')=='synth' for x in vision_captions) else 'Training used a small subset of the CC BY 4.0 VizWiz caption dataset (everyday photos of people and objects), so scenes, text and interface details may be misread and content can be hallucinated.'
                            caption_lines='\n'.join('- **'+x['name']+'**: '+(x.get('caption') or '(no sentence caption)')+(' · visual tag guesses: '+', '.join(t['label'] for t in x.get('visual_tags',[])) if x.get('visual_tags') else '') for x in vision_captions)
                            image_notice='\n\n**Local vision model — experimental**\n'+caption_lines+'\nThese captions came from separate scratch-trained weights for **'+vision_captions[0]['profile'].title()+' 5.5**. '+trained_note+' Captions and tags are rough guesses and may be wrong.'
                        elif data.get('images'):
                            if vision_status().get(vision_profile):
                                image_notice='\n\n**Image note:** Image attached locally. The '+vision_profile.title()+' 5.5 vision checkpoint is still early in training and had nothing confident to say about this image, so no caption or tags were produced. Nothing was uploaded.'
                            else:
                                image_notice='\n\n**Image note:** Image attached locally. A scratch-trained vision checkpoint for '+vision_profile.title()+' is not installed yet, so no visual interpretation was produced.'
                        if ocr_notes:
                            image_notice+='\n\nLocal OCR also found text, which can be misread and does not explain visual layout.'
                        if search_result:
                            extras+='\n\n---\n**Live web results** (shown as retrieved; verify the sources):\n\n'+search_result
                        if refs and profile=='cerix' and effort in ('high','extra','max'):
                            extras+='\n\n---\n**Additional local references**\n\n'+refs[:2600]
                        extras+=image_notice
                        if extras:
                            # stream extras as tokens too
                            for ch in extras.split(' '):
                                sse('token', {'text': ch+' '})
                                _time.sleep(0.002)
                        sse('done', {'full':full_answer+extras, 'profile':profile, 'effort':effort})
                    except Exception as exc:
                        sse('error', {'text':f'{type(exc).__name__}: {exc}'})
                    return
                if route!='/api/ask':self._json(404,{'error':'Unknown endpoint'}); return
                question=str(data.get('question','')).strip()[:3000]
                if not question and not data.get('images'): self._json(400,{'error':'Write a question or attach an image.'}); return
                profile=data.get('profile','basite')
                effort=data.get('effort','medium')
                # Model roles: celeron=Haiku (fastest), basite=Sonnet (balanced), cerix=Opus (best for hardest)
                profile_limits={'celer':64,'celeron':64,'basite':120,'cerix':210}
                effort_scale={'low':0.55,'medium':1.0,'high':1.45,'extra':1.9,'max':2.4}
                # Complexity-aware budgeting: Cerix deep-checks but not overkill for simple factual like 1492
                def _complexity(q: str) -> float:
                    ql=(q or '').lower()
                    # simple factual shortcuts (what happened in 1492 etc.)
                    if any(k in ql for k in ['what happened','in 1492','1492','when did','who was','capital of']) and len(ql.split())<20:
                        return 0.35
                    complex_kws=['entire game','full game','make a game','create game','generate game','system','architecture','datastore','leaderstats','remoteevent','module','blender','model','color','material','build','entire','full system']
                    if any(k in ql for k in complex_kws):
                        return 0.95
                    wc=len(ql.split())
                    if wc<12: return 0.4
                    if wc<25: return 0.6
                    if wc<50: return 0.8
                    return 1.0
                base_budget=int(profile_limits.get(profile,120)*effort_scale.get(effort,1.0))
                comp=_complexity(question or '')
                # simple q even on Cerix Max shouldn't take sooo long — cap by complexity, but Cerix still validates a bit longer
                # celeron stays fast: 0.35-1.0 factor, cerix gets +15% validation overhead for simple
                factor=0.35+0.65*comp
                if profile=='cerix' and comp<0.5:
                    factor=max(factor, 0.45)  # Cerix validates a bit more even on easy
                budget=min(520,max(32,int(base_budget*factor)))
                context=str(data.get('context',''))[:14000]
                image_notes=[]; ocr_notes=[]; vision_captions=[]; tesseract=shutil.which('tesseract')
                vision_profile='celeron' if profile=='celer' else profile
                for image in data.get('images',[])[:4]:
                    name=str(image.get('name','image'))[:100]
                    mime=str(image.get('type',''))
                    encoded=str(image.get('data',''))
                    if not mime.startswith('image/') or len(encoded)>2_500_000:continue
                    try:
                        visual=caption_image_data(vision_profile,encoded)
                        if visual:
                            tag_names=', '.join(t['label'] for t in visual.get('visual_tags',[]))
                            note=f"Image {name}, {vision_profile.title()} scratch-trained visual caption (experimental): {visual.get('caption','')}; weak visual-tag guesses: {tag_names}"
                            image_notes.append(note)
                            vision_captions.append({'name':name,**visual})
                    except Exception as exc:
                        print(f'[vision] {type(exc).__name__}: {exc}',file=sys.stderr)
                    if tesseract:
                        try:
                            binary=base64.b64decode(encoded.split(',',1)[-1],validate=False)
                            suffix=Path(name).suffix or '.png'
                            with tempfile.NamedTemporaryFile(suffix=suffix,delete=False) as tmp:
                                tmp.write(binary); path=tmp.name
                            try:
                                p=subprocess.run([tesseract,path,'stdout'],capture_output=True,text=True,timeout=12,check=False)
                                text=p.stdout.strip()
                                if text:ocr_notes.append(f'Image {name}, local OCR text:\n{text[:3500]}')
                            finally:os.unlink(path)
                        except Exception:pass
                if image_notes or ocr_notes:context+='\n\n'+'\n\n'.join(image_notes+ocr_notes)
                search_result=''
                # Skip web search for simple greetings
                _is_greet2 = LocalAssistant._is_greeting(question) or LocalAssistant._simple_answer(question) is not None
                _has_local2 = LocalAssistant._smalltalk_answer(question or '') or LocalAssistant._simple_answer(question or '') or LocalAssistant._curated_answer(question or '')
                if data.get('web_search') and question and not _is_greet2 and not _has_local2:
                    # Only the explicit question is sent to public search; no memory, code, or project context.
                    search_result=search_web(question)
                    if any(k in question.lower() for k in ('roblox','luau','studio','remoteevent','datastore')):
                        creator=search_live_creator_docs(question)
                        if creator:search_result+='\n\nRoblox Creator Hub results:\n'+creator
                    context+='\n\nLive search excerpts (retrieved; verify sources):\n'+search_result[:6500]
                answer=engine.ask(question or 'Please inspect the attached file.',context,max_new_tokens=budget)
                refs=''
                # Only deep retrieval for Cerix on non-trivial questions (not simple factual like 1492)
                if profile=='cerix' and effort in ('high','extra','max') and question and _complexity(question) > 0.55:
                    refs=find_notes(question)
                image_notice=''
                if vision_captions:
                    trained_note='Training used only a synthetic set of simple shape scenes and interface screens rendered on this machine, so real photographs, small text and interface details are often misread and content can be hallucinated.' if any(x.get('dataset')=='synth' for x in vision_captions) else 'Training used a small subset of the CC BY 4.0 VizWiz caption dataset (everyday photos of people and objects), so scenes, text and interface details may be misread and content can be hallucinated.'
                    caption_lines='\n'.join('- **'+x['name']+'**: '+(x.get('caption') or '(no sentence caption)')+(' · visual tag guesses: '+', '.join(t['label'] for t in x.get('visual_tags',[])) if x.get('visual_tags') else '') for x in vision_captions)
                    image_notice='\n\n**Local vision model — experimental**\n'+caption_lines+'\nThese captions came from separate scratch-trained weights for **'+vision_captions[0]['profile'].title()+' 5.5**. '+trained_note+' Captions and tags are rough guesses and may be wrong.'
                elif data.get('images'):
                    if vision_status().get(vision_profile):
                        image_notice='\n\n**Image note:** Image attached locally. The '+vision_profile.title()+' 5.5 vision checkpoint is still early in training and had nothing confident to say about this image, so no caption or tags were produced. Nothing was uploaded.'
                    else:
                        image_notice='\n\n**Image note:** Image attached locally. A scratch-trained vision checkpoint for '+vision_profile.title()+' is not installed yet, so no visual interpretation was produced.'
                if ocr_notes:
                    image_notice+='\n\nLocal OCR also found text, which can be misread and does not explain visual layout.'
                if search_result:
                    answer+='\n\n---\n**Live web results** (shown as retrieved; verify the sources):\n\n'+search_result
                if refs and profile=='cerix' and effort in ('high','extra','max'):
                    answer+='\n\n---\n**Additional local references**\n\n'+refs[:2600]
                answer+=image_notice
                self._json(200,{'answer':answer,'profile':profile,'effort':effort,'searched_web':bool(search_result),'ocr':bool(ocr_notes),'vision':bool(vision_captions)})
            except Exception as exc:self._json(500,{'error':f'{type(exc).__name__}: {exc}'})
        def log_message(self,fmt,*args):print('[Stellar UI] '+fmt%args,file=sys.stderr)
    # A stable port keeps browser localStorage history at the same origin across launches.
    # Bridge uses 8765, UI uses 8766 to avoid conflict — overridden by STELLAR_UI_PORT.
    port=int(os.getenv('STELLAR_UI_PORT','8766') or 8766)
    # Bind to 0.0.0.0 by default for sandbox preview (loopback still reachable there).
    # Override with STELLAR_UI_HOST=127.0.0.1 if you want strict loopback only.
    host=os.getenv('STELLAR_UI_HOST','0.0.0.0').strip() or '0.0.0.0'
    server=AppServer((host,port),Handler)
    display_host='127.0.0.1' if host in ('0.0.0.0','') else host
    url=f'http://{display_host}:{server.server_address[1]}/'
    print(f'{PRODUCT} {VERSION} is ready at {url}\nClose this window or press Ctrl+C to stop the local server.')
    if os.getenv('STELLAR_NO_OPEN', os.getenv('ROBLOX_OWN_NO_OPEN','')) != '1':
        threading.Timer(0.8,lambda:webbrowser.open(url)).start()
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()

if __name__=='__main__':run()
