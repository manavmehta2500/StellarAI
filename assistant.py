from __future__ import annotations
from pathlib import Path
import json, re, sys, os
import torch
from model import TinyGPT, encode, decode, EOS
from knowledge import find_notes
ROOT=Path(sys.executable).resolve().parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parent
MODEL_PATH=ROOT/'model.pt'
CORPUS_PATH=Path(__file__).resolve().parent/'data'/'roblox_examples.jsonl'

class LocalAssistant:
    def __init__(self):
        cores=os.cpu_count() or 1
        try:
            torch.set_num_threads(1 if cores<=2 else min(2,cores-1))
            torch.set_num_interop_threads(1)
        except RuntimeError:pass
        self.device='cuda' if torch.cuda.is_available() else 'cpu'
        self.model=None; self.context=512; self.metadata={}
        if MODEL_PATH.exists():
            ckpt=torch.load(MODEL_PATH,map_location='cpu',weights_only=True)
            self.context=int(ckpt.get('context',512)); self.metadata=ckpt
            self.model=TinyGPT(context=self.context).to(self.device)
            self.model.load_state_dict(ckpt['state_dict']); self.model.eval()
        self.examples=[]
        if CORPUS_PATH.exists():
            self.examples=[json.loads(line) for line in CORPUS_PATH.read_text(encoding='utf-8').splitlines() if line.strip()]
        data_dir=Path(__file__).resolve().parent/'data'
        vocab_path=data_dir/'known_words.txt'
        self.known_words=set(vocab_path.read_text(encoding='utf-8').splitlines()) if vocab_path.exists() else set()
        bigram_path=data_dir/'known_bigrams.txt'
        self.known_bigrams={tuple(line.split('\t',1)) for line in bigram_path.read_text(encoding='utf-8').splitlines() if '\t' in line} if bigram_path.exists() else set()
        trigram_path=data_dir/'known_trigrams.txt'
        self.known_trigrams={tuple(line.split('\t')) for line in trigram_path.read_text(encoding='utf-8').splitlines() if line.count('\t')==2} if trigram_path.exists() else set()
    @staticmethod
    def _terms(text):
        return set(re.findall(r"[a-z0-9_]+", text.lower()))-{'the','and','for','how','what','does','make','can','with','from','your','this','that','are','is','do','i','a','to','in','my','it'}
    def _nearest(self, question):
        q=self._terms(question)
        if not q: return None,0.0
        best=None; bestscore=0.0
        for ex in self.examples:
            e=self._terms(ex['user'])
            score=len(q&e)/max(1,len(q|e))
            if score>bestscore: best,bestscore=ex,score
        return best,bestscore
    @staticmethod
    def _is_greeting(q: str) -> bool:
        return LocalAssistant._smalltalk_answer(q) is not None
    @staticmethod
    def _smalltalk_answer(q: str):
        ql = q.lower().strip().rstrip('!?.')
        if re.match(r"^(hi|hello|hey|hiya|yo|howdy|good morning|good afternoon|good evening)[\s!.,]*$", ql) or ql in ("hey there","hi there"):
            return "Hey! 👋 I'm Stellar — your local assistant. How can I help today?"
        if re.match(r"^(how are you|how r u|how are you doing|hows it going|how's it going)", ql):
            return "I'm doing well, thanks for asking! Ready to help — what are you working on?"
        if re.match(r"^(whats up|what's up|sup|sup dude)", ql):
            return "Not much — just here and ready to help. What's up with you?"
        if re.match(r"^(thanks|thank you|thx|ty)[\s!.,]*$", ql):
            return "You're welcome! Let me know if there's anything else."
        if re.match(r"^(bye|goodbye|see you|good night)[\s!.,]*$", ql):
            return "Bye for now! 👋 Come back any time you need help."
        if re.match(r"^(who are you|what are you)", ql):
            return "I'm Stellar, your local assistant. I can help with Roblox/Luau coding, debugging, and questions using the notes and models bundled on this machine."
        if ql in ("ok","okay","yes","yeah","yep","cool","nice","great","test","testing"):
            return "Got it 👍 What would you like help with?"
        if ql in ("no","nope"):
            return "No problem — what would you like to do instead?"
        if re.match(r"^(what can you do|help|what do you do)", ql):
            return "I can help with Roblox/Luau scripting, debugging errors, explaining concepts, and checking the bundled offline notes. Try asking about a script, an error, or a system you want to build."
        return None
    @staticmethod
    def _curated_answer(q: str):
        ql=q.lower()
        if "joke" in ql:
            return "Why did the Roblox developer go broke? Because he used up all his cache! 😄"
        if "poem" in ql:
            topic=(ql.split("about",1)[1].strip().rstrip('?.!') if "about" in ql else "the stars")
            return f"Softly shining, calm and bright,\n{topic} drift through the quiet night.\nA gentle pause, a moment true —\nthis little poem was made for you."
        if ql.strip().rstrip('?') in ("what is luau","what's luau","explain luau"):
            return "Luau is Roblox's programming language — a fast, sandboxed version of Lua 5.1 with optional typing (like `--!strict`), string interpolation, and Roblox-specific APIs. You write it in Scripts, LocalScripts and ModuleScripts inside Roblox Studio."
        if "datastore" in ql or "data store" in ql:
            return ("Use DataStoreService from a server Script only:\n\n```lua\nlocal DataStoreService = game:GetService(\"DataStoreService\")\nlocal store = DataStoreService:GetDataStore(\"PlayerData_v1\")\n\nlocal ok, data = pcall(function() return store:GetAsync(\"user_\" .. player.UserId) end)\nif ok then -- use `data or {}` as the saved table\nelse warn(data) end\n```\n\nWrap every call in `pcall`, save on PlayerRemoving/BindToClose, and never trust data sent from the client.")
        if "leaderstats" in ql:
            return ("Create leaderstats from a server Script when a player joins:\n\n```lua\ngame.Players.PlayerAdded:Connect(function(player)\n    local stats = Instance.new(\"Folder\")\n    stats.Name = \"leaderstats\"\n    local coins = Instance.new(\"IntValue\")\n    coins.Name = \"Coins\"\n    coins.Value = 0\n    coins.Parent = stats\n    stats.Parent = player\nend)\n```\n\nChange the values only on the server so exploiters can't set their own.")
        if "remoteevent" in ql and any(k in ql for k in ("exploit","secure","validate","cheat")):
            return "Treat every RemoteEvent argument as untrusted: connect with `OnServerEvent` on the server, check the player, argument types, ranges, cooldowns and distance/state, and keep currency, damage and rewards calculated on the server. Never let the client tell the server the outcome — only what it wants to do."
        if any(k in ql for k in ("entire game","full game","make me a game","make a game","create a game")):
            return ("A whole game is a big build, so let's do it in pieces that each work:\n\n1. **Core loop** — what the player does minute to minute\n2. **Map & spawn** — baseplate, spawn, simple environment\n3. **leaderstats & DataStore** — server-only stats that save\n4. **Shop/rewards** — server-validated purchases\n5. **Polish** — UI, sounds, playtesting\n\nTell me the game type (obby, tycoon, simulator…) and I'll write step 1 with working Luau code.")
        return None
    @staticmethod
    def _simple_answer(q: str):
        ql = q.lower().strip().rstrip('?')
        # Safe arithmetic: "what is 2+2", "2 + 2", "what is 12 * 3", "10 / 4"
        m = re.match(r"^(?:what is|what's|calculate)?\s*(-?\d+(?:\.\d+)?)\s*([+\-*/x])\s*(-?\d+(?:\.\d+)?)$", ql)
        if m:
            a,op,b = float(m.group(1)), m.group(2), float(m.group(3))
            if op == '/' and b == 0: return "You can't divide by zero."
            r = {'+':a+b,'-':a-b,'*':a*b,'x':a*b,'/':a/b}[op]
            fmt = lambda v: str(int(v)) if v==int(v) else str(round(v,6))
            return f"{fmt(a)} {'×' if op in '*x' else op} {fmt(b)} = {fmt(r)}"
        if "1492" in ql: return "In 1492, Christopher Columbus sailed from Spain and reached the Americas, making landfall in the Caribbean."
        cap = {"capital of france":"Paris is the capital of France.","capital of the uk":"London is the capital of the United Kingdom.","capital of england":"London is the capital of England.","capital of japan":"Tokyo is the capital of Japan.","capital of germany":"Berlin is the capital of Germany.","capital of italy":"Rome is the capital of Italy.","capital of spain":"Madrid is the capital of Spain.","capital of the usa":"Washington, D.C. is the capital of the United States.","capital of america":"Washington, D.C. is the capital of the United States."}
        for k,v in cap.items():
            if k in ql: return v
        return None

    def ask_stream(self, question:str, context:str='', max_new_tokens:int=1200):
        """Generator yielding {type, text} events like Claude/Arena: thinking, tool, token, done.
        Thinking shows complexity, model choice, retrieval — then streams tokens with typing effect."""
        import time as _time
        example,score=self._nearest(question)
        # Determine complexity/model for thinking
        ql=question.lower()
        is_simple = any(k in ql for k in ['what happened','in 1492','1492','when did','who was','capital of']) and len(ql.split())<20
        is_complex = any(k in ql for k in ['entire game','full game','make a game','create game','generate game','system','architecture','datastore','leaderstats','remoteevent','module','blender','model','color','material','build','entire'])
        # check simple answer first
        simple = self._simple_answer(question)
        is_greeting = self._is_greeting(question)
        comp = "simple factual" if is_simple else ("complex system" if is_complex else "general")
        # Quick greeting / simple answer bypass — no thinking, no tools, just direct like Claude
        if is_greeting:
            greet = self._smalltalk_answer(question) or "Hey! 👋 I'm Stellar — your local assistant. How can I help today?"
            for chunk in self._stream_text(greet): yield {"type":"token","text":chunk}
            yield {"type":"done","text":""}
            return
        if simple:
            for chunk in self._stream_text(simple): yield {"type":"token","text":chunk}
            yield {"type":"done","text":""}
            return
        # Thinking preamble — only for non-trivial, subtle like Claude, not for greetings/simple
        if is_simple or is_complex or len(question.split())>4:
            yield {"type":"thinking_open","text":"Thinking..."}
            if is_simple:
                yield {"type":"thinking","text":"Straightforward factual question — recall the answer directly, keep it concise."}
            elif is_complex:
                yield {"type":"thinking","text":"This is a more involved request — break down what user wants, consider steps and structure, check if I have relevant offline notes."}
            else:
                yield {"type":"thinking","text":"Understand what user is asking, pull relevant context, plan a helpful response."}
            if example and score>0.30:
                yield {"type":"thinking","text":f"Found relevant local notes that might help — will use them if useful."}
            yield {"type":"thinking_close","text":"Done thinking"}
        # Produce the final (quality-filtered) answer first, then stream it.
        # Streaming raw sampled tokens bypassed ask()'s low-confidence filter and
        # showed gibberish live, then appended a contradictory "filtered" note.
        ans=self.ask(question, context, max_new_tokens=max_new_tokens)
        for chunk in self._stream_text(ans):
            yield {"type":"token","text":chunk}
        yield {"type":"done","text":""}
        return

    def _stream_text(self, text, chunk=18):
        # Helper to stream curated text word-by-word — faster & smoother like Claude
        import time as _t
        words=text.split(" ")
        buf=""
        for i,w in enumerate(words):
            buf+= w + (" " if i<len(words)-1 else "")
            if len(buf)>=chunk or w.endswith("\n"):
                yield buf
                buf=""
                _t.sleep(0.0015)  # was 0.006 — much smoother
        if buf: yield buf

    def ask(self, question:str, context:str='', max_new_tokens:int=1200) -> str:
        # Quick greeting / simple answer bypass
        smalltalk = self._smalltalk_answer(question)
        if smalltalk:
            return smalltalk
        simple = self._simple_answer(question)
        if simple:
            return simple
        curated = self._curated_answer(question)
        if curated:
            return curated
        example,score=self._nearest(question)
        if len(question.split())<=2 and not (example and score>=0.58):
            return "Got it — could you tell me a bit more about what you'd like help with? For example, a Roblox/Luau script, an error you're seeing, or a system you want to build."
        notes=find_notes(question)[:1400]
        if self.model is not None and example and score>=0.58:
            # For near-duplicate FAQs prefer the exact hand-checked training answer over noisy sampling.
            return ('Closest hand-written answer from the local Roblox/Luau example corpus:\n\n'
                    + example['assistant'] + '\n\nOffline references:\n' + notes[:900])
        if self.model is None:
            if example and score>=0.18:
                return ('Local retrieval result from the bundled example and note corpus (not neural generation):\n\n'
                        + example['assistant'] + '\n\nRelated offline notes:\n' + notes + '\n\n'
                        'The from-scratch neural model is not trained yet. Run train_model.cmd to train it. This small model will still need checking.')
            return ('The from-scratch neural model has not been trained yet. Run train_model.cmd first. '
                    'No cloud AI or pretrained model is used. Here are the closest offline reference notes:\n\n' + notes)
        # Keep the actual question and code in the context window; trim reference text first.
        head="Roblox Luau assistant. Be correct. Server validates client requests.\n"
        qpart=f"### User\n{question.strip()[:800]}\n"
        cpart=f"Project context:\n{context[:900]}\n" if context else ""
        related=(f"Similar example: {example['user']}\n{example['assistant'][:500]}\n" if example and score>=0.10 else '')
        fixed=encode(head+qpart+"### Assistant\n")
        room=max(0,self.context-len(fixed)-1)
        context_bytes=encode(cpart)[:min(220,room)]
        room-=len(context_bytes)
        example_bytes=encode(related)[:min(160,max(0,room))]
        room-=len(example_bytes)
        note_bytes=encode("Offline notes: "+notes)[:max(0,min(120,room))]
        prompt_ids=encode(head)+note_bytes+example_bytes+context_bytes+encode(qpart+"### Assistant\n")
        ids=prompt_ids[-(self.context-1):]
        x=torch.tensor([ids],dtype=torch.long,device=self.device)
        generated=[]
        with torch.inference_mode():
            for _ in range(max(1,min(int(max_new_tokens),2400))):
                logits=self.model(x[:,-self.context:])[:,-1,:].squeeze(0).clone()
                logits[257]=-1e9
                for token in set(generated[-100:]):
                    logits[token] = logits[token]/1.12 if logits[token]>0 else logits[token]*1.12
                # Restrict sampling to plausible byte/EOS candidates to reduce random noise.
                values,indices=torch.topk(logits,12)
                filtered=torch.full_like(logits,float('-inf')); filtered[indices]=values
                probs=torch.softmax(filtered/0.58,dim=-1)
                nxt=int(torch.multinomial(probs,1).item())
                if nxt==EOS: break
                generated.append(nxt)
                x=torch.cat([x,torch.tensor([[nxt]],device=self.device)],dim=1)
                if len(generated)>80 and decode(generated[-12:]).endswith('### User'):
                    break
        result=decode(generated).strip()
        if len(result)<20 and example and score>=0.12:
            result=example['assistant']
        if not result and example:
            result=example['assistant']
        # Suppress very low-coherence drafts instead of presenting random-looking text as usable code.
        word_tokens=re.findall(r"[A-Za-z][A-Za-z0-9_]{1,}",result.lower())
        if len(word_tokens)>=4 and self.known_words:
            known_ratio=sum(1 for word in word_tokens if word in self.known_words)/len(word_tokens)
            triples=list(zip(word_tokens,word_tokens[1:],word_tokens[2:]))
            triple_ratio=(sum(1 for triple in triples if triple in self.known_trigrams)/len(triples)) if triples else 0.0
            if known_ratio<0.82 or (len(triples)>=10 and triple_ratio<0.28) or (len(triples)>=2 and triple_ratio<0.10 and len(word_tokens)<40):
                if example and score>=0.22:
                    return ('I filtered a low-confidence neural draft. Here is the closest curated local answer instead:\n\n'
                            + example['assistant'] + '\n\nOffline references:\n' + notes[:900])
                return ('I filtered a low-confidence neural draft rather than show unreliable code. The from-scratch model has limited language ability. '
                        'Here are the closest local reference notes. Naming the language, file type, or exact error usually finds better material:\n\n' + notes[:1800])
        return result or 'The small custom model returned no text. Check the local reference search and try a narrower question.'
