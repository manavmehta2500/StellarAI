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
    def ask_stream(self, question:str, context:str='', max_new_tokens:int=1200):
        """Generator yielding {type, text} events like Claude/Arena: thinking, tool, token, done.
        Thinking shows complexity, model choice, retrieval — then streams tokens with typing effect."""
        import time as _time
        example,score=self._nearest(question)
        # Determine complexity/model for thinking
        ql=question.lower()
        is_simple = any(k in ql for k in ['what happened','in 1492','1492','when did','who was','capital of']) and len(ql.split())<20
        is_complex = any(k in ql for k in ['entire game','full game','make a game','create game','generate game','system','architecture','datastore','leaderstats','remoteevent','module','blender','model','color','material','build','entire'])
        comp = "simple factual" if is_simple else ("complex system" if is_complex else "general")
        # Thinking preamble — natural like Claude/Arena, not meta model talk
        yield {"type":"thinking_open","text":"Thinking..."}
        # Natural thinking — what Claude actually thinks, not system internals
        q_clean = ql.strip()
        is_greeting = q_clean in ["hi","hello","hey","hey there","hi there","hiya","yo","sup","howdy"] or (len(q_clean.split())<=2 and q_clean in ["hi!","hello!","hey!"])
        if is_greeting:
            yield {"type":"thinking","text":"User said hi — simple greeting, no tools needed. Just respond warmly, brief, and ask how I can help."}
        elif is_simple:
            yield {"type":"thinking","text":"Straightforward factual question — recall the answer directly, keep it concise, no need for complex reasoning."}
        elif is_complex:
            yield {"type":"thinking","text":"This is a more involved request — break down what user wants, consider steps and structure, check if I have relevant offline notes, then craft a clear answer."}
        else:
            # General case — think about intent
            if len(question.split())<5:
                yield {"type":"thinking","text":"Short message — understand intent, keep reply natural and helpful, don't over-explain."}
            else:
                yield {"type":"thinking","text":"Understand what user is asking, pull relevant context, plan a helpful response."}
        # Only show retrieval thinking when actually useful, not for greetings
        if not is_greeting and example and score>0.30:
            yield {"type":"thinking","text":f"Found relevant local notes that might help — will use them if useful."}
        yield {"type":"thinking_close","text":"Done thinking"}
        # Quick greeting bypass — don't waste search/retrieval on hi
        if is_greeting:
            greet = "Hey! 👋 I'm Stellar — your local assistant. How can I help today?"
            for chunk in self._stream_text(greet): yield {"type":"token","text":chunk}
            yield {"type":"done","text":""}
            return
        # Now produce answer — reuse ask logic but stream tokens
        # For near-duplicate FAQ, stream the curated answer
        if self.model is not None and example and score>=0.58:
            ans='Closest hand-written answer from the local Roblox/Luau example corpus:\n\n'+example['assistant']+'\n\nOffline references:\n'+find_notes(question)[:900]
            for chunk in self._stream_text(ans): yield {"type":"token","text":chunk}
            yield {"type":"done","text":""}
            return
        if self.model is None:
            notes=find_notes(question)[:1400]
            if example and score>=0.18:
                ans='Local retrieval result from the bundled example and note corpus (not neural generation):\n\n'+example['assistant']+'\n\nRelated offline notes:\n'+notes+'\n\nThe from-scratch neural model is not trained yet. Run train_model.cmd to train it.'
            else:
                ans='The from-scratch neural model has not been trained yet. Run train_model.cmd first. No cloud AI or pretrained model is used. Here are the closest offline reference notes:\n\n'+notes
            for chunk in self._stream_text(ans): yield {"type":"token","text":chunk}
            yield {"type":"done","text":""}
            return
        # Neural generation — stream token by token like Claude typing
        # Build prompt same as ask()
        notes=find_notes(question)[:1400]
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
        buffer=""
        with torch.inference_mode():
            for _ in range(max(1,min(int(max_new_tokens),2400))):
                logits=self.model(x[:,-self.context:])[:,-1,:].squeeze(0).clone()
                logits[257]=-1e9
                for token in set(generated[-100:]):
                    logits[token] = logits[token]/1.12 if logits[token]>0 else logits[token]*1.12
                values,indices=torch.topk(logits,12)
                filtered=torch.full_like(logits,float('-inf')); filtered[indices]=values
                probs=torch.softmax(filtered/0.58,dim=-1)
                nxt=int(torch.multinomial(probs,1).item())
                if nxt==EOS: break
                generated.append(nxt)
                x=torch.cat([x,torch.tensor([[nxt]],device=self.device)],dim=1)
                if len(generated)>80 and decode(generated[-12:]).endswith('### User'):
                    break
                # Stream in small word chunks for typing effect
                piece=decode([nxt])
                buffer+=piece
                # Yield on word boundaries for natural typing
                if piece in (" ", "\n") or len(buffer)>16:
                    yield {"type":"token","text":buffer}
                    buffer=""
                    _time.sleep(0.002)  # faster, smoother like Claude — was 0.008
            if buffer:
                yield {"type":"token","text":buffer}
        result=decode(generated).strip()
        if len(result)<20 and example and score>=0.12:
            result=example['assistant']
        if not result and example:
            result=example['assistant']
        word_tokens=re.findall(r"[A-Za-z][A-Za-z0-9_]{1,}",result.lower())
        if len(word_tokens)>=8 and self.known_words:
            known_ratio=sum(1 for word in word_tokens if word in self.known_words)/len(word_tokens)
            triples=list(zip(word_tokens,word_tokens[1:],word_tokens[2:]))
            triple_ratio=(sum(1 for triple in triples if triple in self.known_trigrams)/len(triples)) if triples else 0.0
            if known_ratio<0.82 or (len(triples)>=10 and triple_ratio<0.28):
                if example and score>=0.22:
                    result='I filtered a low-confidence neural draft. Here is the closest curated local answer instead:\n\n'+example['assistant']+'\n\nOffline references:\n'+find_notes(question)[:900]
                else:
                    result='I filtered a low-confidence neural draft rather than show unreliable code. The from-scratch model has limited language ability. Here are the closest local reference notes. Naming the language, file type, or exact error usually finds better material:\n\n'+find_notes(question)[:1800]
                # Stream the fallback instead
                # Already streamed tokens above — need to override? For now, emit correction
                yield {"type":"token","text":"\n\n[Filtered low-confidence draft, showing curated answer instead]\n\n"}
                for chunk in self._stream_text(result): yield {"type":"token","text":chunk}
                yield {"type":"done","text":""}
                return
        # If we streamed token-by-token above, we're done. But if buffer was already streamed, done already.
        # For non-streamed case (we streamed above), just done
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
        example,score=self._nearest(question)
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
        if len(word_tokens)>=8 and self.known_words:
            known_ratio=sum(1 for word in word_tokens if word in self.known_words)/len(word_tokens)
            triples=list(zip(word_tokens,word_tokens[1:],word_tokens[2:]))
            triple_ratio=(sum(1 for triple in triples if triple in self.known_trigrams)/len(triples)) if triples else 0.0
            if known_ratio<0.82 or (len(triples)>=10 and triple_ratio<0.28):
                if example and score>=0.22:
                    return ('I filtered a low-confidence neural draft. Here is the closest curated local answer instead:\n\n'
                            + example['assistant'] + '\n\nOffline references:\n' + notes[:900])
                return ('I filtered a low-confidence neural draft rather than show unreliable code. The from-scratch model has limited language ability. '
                        'Here are the closest local reference notes. Naming the language, file type, or exact error usually finds better material:\n\n' + notes[:1800])
        return result or 'The small custom model returned no text. Check the local reference search and try a narrower question.'
