"""Train the Stellar text model from random initialization, or continue its own checkpoint."""
from __future__ import annotations
import argparse, json, random
from array import array
from pathlib import Path
import torch
import torch.nn.functional as F
from model import TinyGPT, EOS

ROOT=Path(__file__).resolve().parent

def load_stream(path:Path,qa_repeats:int):
    # Compact 16-bit storage avoids millions of Python-int objects.
    # Q&A examples are oversampled so reference docs do not dominate instruction data.
    ids=array('H'); qa=[]
    for line in path.read_text(encoding='utf-8').splitlines():
        line=line.strip()
        if not line:continue
        obj=json.loads(line)
        qa.append(f"### User\n{obj['user'].strip()}\n### Assistant\n{obj['assistant'].strip()}\n")
    for _ in range(max(1,qa_repeats)):
        for record in qa:
            ids.extend(record.encode('utf-8',errors='replace')); ids.append(EOS)
    # Local Creator Hub Markdown and original offline notes are used as text corpus.
    for md in sorted((ROOT/'data').rglob('*.md')):
        if md.name.lower() in {'readme.md'}:continue
        try:text=md.read_text(encoding='utf-8',errors='replace')
        except OSError:continue
        if len(text)<30:continue
        label='Local reference' if md.name=='general_notes.md' else 'Roblox reference'
        ids.extend(f"### {label}: {md.stem}\n{text}\n".encode('utf-8',errors='replace')); ids.append(EOS)
    return torch.tensor(ids,dtype=torch.long)

def save_checkpoint(path,model,context,total_steps,stream_size,qa_repeats,session_steps):
    path.parent.mkdir(parents=True,exist_ok=True)
    torch.save({'state_dict':{k:v.detach().cpu() for k,v in model.state_dict().items()},
        'context':context,'width':128,'heads':4,'layers':4,'trained_steps':total_steps,
        'corpus_tokens':stream_size,'qa_repeats':qa_repeats,'last_session_steps':session_steps},path)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--steps',type=int,default=14400,help='Additional updates to run.')
    ap.add_argument('--resume',action='store_true',help='Continue from the existing checkpoint at --out.')
    ap.add_argument('--batch-size',type=int,default=4)
    ap.add_argument('--context',type=int,default=512)
    ap.add_argument('--qa-repeats',type=int,default=60)
    ap.add_argument('--lr',type=float,default=3e-4)
    ap.add_argument('--data',type=Path,default=ROOT/'data'/'roblox_examples.jsonl')
    ap.add_argument('--out',type=Path,default=ROOT/'model.pt')
    args=ap.parse_args()
    random.seed(42); torch.manual_seed(42); torch.set_num_threads(2)
    device='cuda' if torch.cuda.is_available() else 'cpu'
    stream=load_stream(args.data,args.qa_repeats)
    if len(stream)<args.context+2:raise SystemExit('Training corpus too small for selected context length.')
    base_steps=0
    model=TinyGPT(context=args.context)
    if args.resume:
        if not args.out.exists():raise SystemExit(f'Cannot resume: checkpoint not found: {args.out}')
        ckpt=torch.load(args.out,map_location='cpu',weights_only=True)
        if int(ckpt.get('context',args.context))!=args.context:raise SystemExit('Checkpoint context does not match requested context.')
        model.load_state_dict(ckpt['state_dict']); base_steps=int(ckpt.get('trained_steps',0))
        print(f'Continuing the custom model from step {base_steps:,}; optimizer state restarts fresh.',flush=True)
    else:
        print('Starting from random weights (no pretrained checkpoint).',flush=True)
    model=model.to(device)
    opt=torch.optim.AdamW(model.parameters(),lr=args.lr,weight_decay=0.1)
    print(f'Device: {device}; corpus stream: {len(stream):,} bytes; Q&A repeats: {args.qa_repeats}; '
          f'additional steps: {args.steps:,}; learning rate: {args.lr:g}',flush=True)
    model.train(); loss_sum=0
    for step in range(1,args.steps+1):
        starts=torch.randint(0,len(stream)-args.context-1,(args.batch_size,))
        x=torch.stack([stream[s:s+args.context] for s in starts]).to(device)
        y=torch.stack([stream[s+1:s+args.context+1] for s in starts]).to(device)
        logits=model(x)
        loss=F.cross_entropy(logits.reshape(-1,258),y.reshape(-1))
        opt.zero_grad(set_to_none=True); loss.backward(); torch.nn.utils.clip_grad_norm_(model.parameters(),1.0); opt.step()
        loss_sum+=loss.item(); total=base_steps+step
        if step%100==0 or step==1:print(f'additional {step}/{args.steps} | total {total:,} | loss {loss_sum/min(step,100):.3f} | {device}',flush=True)
        if step%100==0:loss_sum=0
        if step%2000==0:
            save_checkpoint(args.out,model,args.context,total,len(stream),args.qa_repeats,step)
            print(f'Checkpoint saved at total step {total:,}: {args.out}',flush=True)
    save_checkpoint(args.out,model,args.context,base_steps+args.steps,len(stream),args.qa_repeats,args.steps)
    print(f'Training complete: total steps {base_steps+args.steps:,}; saved {args.out}. Training loss is not a validation score.',flush=True)
if __name__=='__main__':main()
